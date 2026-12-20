// Headless Chrome CDP end-to-end check for the 小千千 website v2 (server/web).
// Covers: 线上聊天 via local brain service, board live sync, 控制聊天 panel,
// and 阿里云直连 (file:// page, mocked DashScope fetch, dummy key only).
// Run: node tools/web_ui_test.mjs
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
const PORT = 9333;
const BASE = 'http://127.0.0.1:8000';
const FILE_PAGE = pathToFileURL(path.resolve('server/web/index.html')).href;
const OUT = path.resolve('tools/ui_shots');
fs.mkdirSync(OUT, { recursive: true });
const userDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ui-test-'));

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
  async function waitFor(desc, fn, timeout = 30000, interval = 250) {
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
    if (document.readyState !== 'complete' || !document.getElementById('pill-online') || !document.getElementById('pill-mode') || !document.getElementById('now-playing') || !document.getElementById('ctrl-line')) return { blank: true, msgs: [], pills: { online: '' }, allTags: [], viewChat: false, viewControl: false };
    const vis = (id) => { const e = document.getElementById(id); return !!e && !e.classList.contains('hidden'); };
    const msgs = [...document.querySelectorAll('#chat .msg')].map(m => ({
      role: m.className.replace('msg ', ''),
      text: (m.querySelector('.bubble')?.textContent || '').trim(),
      tags: [...m.querySelectorAll('.tag')].map(t => ({ text: t.textContent, cls: t.className })),
      replay: !!m.querySelector('.replay-btn'),
      replayLabel: (m.querySelector('.replay-btn')?.textContent || '').trim(),
      avatar: m.querySelector('.msg-avatar')?.getAttribute('src') || '',
      typing: !!m.querySelector('.typing')
    }));
    const pills = Object.fromEntries(['online','mode','lamp','vol'].map(k => [k, document.getElementById('pill-'+k).textContent.trim()]));
    const badge = (id) => document.getElementById(id).classList.contains('on');
    const chip = document.getElementById('route-chip');
    return {
      n: msgs.length, msgs, pills,
      allTags: msgs.flatMap(m => m.tags),
      playing: document.getElementById('now-playing').textContent.trim(),
      songsOn: [...document.querySelectorAll('.song-btn.on')].map(b => b.dataset.song),
      songCount: document.querySelectorAll('.song-btn').length,
      btnsOn: [...document.querySelectorAll('.cmd-btn.on')].map(b => b.textContent.trim()),
      cta: [...document.querySelectorAll('.cmd-btn.cta')].map(b => b.textContent.trim()),
      lanUrl: document.getElementById('lan-url').textContent.trim(),
      tabOn: [...document.querySelectorAll('#tabs .tab.on')].map(b => b.dataset.tab),
      viewChat: vis('view-chat'), viewControl: vis('view-control'),
      routeChip: { text: chip.textContent.trim(), cls: chip.className },
      routeOn: [...document.querySelectorAll('#route-seg .seg-btn.on')].map(b => b.dataset.route),
      ctrlState: document.getElementById('ctrl-state').textContent.trim(),
      boardNote: document.getElementById('board-note').textContent.trim(),
      logs: [...document.querySelectorAll('#board-log .log-item')].map(it => ({
        text: (it.querySelector('.log-text')?.textContent || '').trim(),
        tag: (it.querySelector('.tag')?.textContent || '').trim(),
        reply: (it.querySelector('.log-reply')?.textContent || '').trim()
      })),
      emptyLog: !!document.querySelector('#board-log .log-empty'),
      stageLine: document.getElementById('stage-line').textContent.trim(),
      ctrlLine: document.getElementById('ctrl-line').textContent.trim(),
      badges: { service: badge('badge-service'), cloud: badge('badge-cloud'), board: badge('badge-board'), board2: badge('badge-board2'), queue2: badge('badge-queue2') },
      modalHidden: document.getElementById('cloud-modal').classList.contains('hidden'),
      overflowX: document.documentElement.scrollWidth - window.innerWidth,
      vw: window.innerWidth, vh: window.innerHeight
    };
  }`;
  const probe = () => ev(`(${probeFn})()`);
  const brain = async () => (await fetch(BASE + '/status', { cache: 'no-store' })).json();
  // the physical board is live and may be busy talking/listening: never abort on this
  const waitQueued0 = async (timeout = 45000) => {
    try {
      await waitFor('board queue drained', async () => (await brain()).queued === 0, timeout, 400);
      return true;
    } catch (e) {
      console.log('  (warn: board queue still busy after ' + timeout + 'ms, continuing)');
      return false;
    }
  };
  async function ctl(text) {
    const r = await fetch(BASE + '/control', { method: 'POST', headers: { 'Content-Type': 'text/plain; charset=utf-8' }, body: text });
    return r.json();
  }
  // The board may be mid-conversation (leftover music, volume, lamp) before the run:
  // bring it to a known idle state so the checks below are deterministic.
  async function calmBoard() {
    let st = await brain();
    if (!st.online) { console.log('  board offline, skipping normalization'); return; }
    if (st.sleeping) {
      await ctl('醒醒');
      await waitFor('board awake', async () => !(await brain()).sleeping, 45000, 400);
      await sleep(900);
    }
    st = await brain();
    if (st.playing) {
      await ctl('别放了');
      await waitFor('board stopped', async () => { const b = await brain(); return !b.playing && b.queued === 0; }, 60000, 400);
      await sleep(900);
    }
    st = await brain();
    for (let i = 0; i < 3 && st.vol !== 0; i++) {
      const before = Math.abs(st.vol);
      await ctl(st.vol < 0 ? '大声点' : '小声点');
      await waitFor('board volume step', async () => { const b = await brain(); return b.queued === 0 && (b.vol === 0 || Math.abs(b.vol) < before); }, 25000, 400);
      st = await brain();
      await sleep(900);
    }
    st = await brain();
    if (st.lamp) {
      await ctl('关灯');
      await waitFor('board lamp off', async () => { const b = await brain(); return !b.lamp && b.queued === 0; }, 45000, 400);
      await sleep(900);
    }
    await fetch(BASE + '/reset', { method: 'POST' });
    st = await brain();
    console.log('  board normalized:', JSON.stringify({ online: st.online, playing: st.playing, sleeping: st.sleeping, lamp: st.lamp, vol: st.vol, queued: st.queued }));
  }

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
  async function clickBtn(sel, text) {
    const ok = await ev(`(() => { const b = [...document.querySelectorAll(${JSON.stringify(sel)})].find(x => x.textContent.trim() === ${JSON.stringify(text)}); if (!b) return false; b.click(); return true; })()`);
    if (!ok) throw new Error('button not found: ' + sel + ' ' + text);
  }
  async function sendChat(text) {
    await ev(`(() => { const i = document.getElementById('input'); i.value = ${JSON.stringify(text)}; i.dispatchEvent(new Event('input', { bubbles: true })); document.getElementById('send').click(); return true; })()`);
  }
  async function sendBoard(text) {
    await ev(`(() => { const i = document.getElementById('board-input'); i.value = ${JSON.stringify(text)}; i.dispatchEvent(new Event('input', { bubbles: true })); document.getElementById('board-form').requestSubmit(); return true; })()`);
  }
  async function clickTab(name) {
    await clickBtn('#tabs .tab', name);
    await sleep(150);
  }

  // fresh shared memory + known board state for a deterministic run
  await calmBoard();

  // ============ 1. load 线上聊天 (service route) ============
  await S('Page.navigate', { url: BASE + '/' });
  await waitFor('initial status', async () => { const p = await probe(); return p.pills.online.includes('在线') && p.viewChat; }, 15000);
  await sleep(700);
  let s = await probe();
  const imgs = await ev(`(() => [...document.querySelectorAll('img')].map(i => ({src: i.getAttribute('src'), ok: i.complete && i.naturalWidth > 0, w: i.naturalWidth, h: i.naturalHeight})))()`);
  const srcs = imgs.map((i) => i.src);
  check('all images loaded (avatar + face + full-body art)', imgs.length >= 4 && imgs.every((i) => i.ok), JSON.stringify(imgs.map((i) => i.src + ':' + i.w + 'x' + i.h)));
  check('art assets used: avatar.png, avatar_face.png, xiaoqianqian.jpg', srcs.includes('avatar.png') && srcs.includes('avatar_face.png') && srcs.includes('xiaoqianqian.jpg'), JSON.stringify([...new Set(srcs)]));
  const stageDims = await ev(`(() => { const a = document.querySelector('#view-chat .stage-art'); const r = a.getBoundingClientRect(); return {w: Math.round(r.width), h: Math.round(r.height), cw: a.clientWidth, ch: a.clientHeight}; })()`);
  check('full-body art visible on stage', stageDims.w > 200 && stageDims.h > 300, JSON.stringify(stageDims));
  check('chat tab active, control view hidden', s.tabOn.join() === 'chat' && s.viewChat && !s.viewControl, JSON.stringify(s.tabOn));
  check('route chip: local service active', s.routeChip.cls.includes('ok') && s.routeChip.text.includes('本地服务'), s.routeChip.text);
  check('route seg: auto selected', s.routeOn.join() === 'auto');
  check('stage badges: service+board on, cloud off', s.badges.service && s.badges.board && !s.badges.cloud, JSON.stringify(s.badges));
  check('greeting bubble with face avatar', s.msgs.length === 1 && s.msgs[0].role === 'bot' && s.msgs[0].text.includes('用户') && s.msgs[0].avatar === 'avatar_face.png', JSON.stringify(s.msgs[0]));
  check('status pills rendered', s.pills.mode.length > 0 && s.pills.lamp.length > 0 && s.pills.vol.length > 0, JSON.stringify(s.pills));
  check('desktop no horizontal overflow', s.overflowX <= 0, 'overflowX=' + s.overflowX);
  await shot('01_desktop_chat_idle.png');

  // route seg override: cloud without key -> warn, back to auto -> ok
  await clickBtn('#route-seg .seg-btn', '阿里云直连');
  s = await probe();
  check('route seg cloud without key -> warn chip', s.routeOn.join() === 'cloud' && s.routeChip.cls.includes('warn') && s.routeChip.text.includes('API Key'), s.routeChip.text);
  await clickBtn('#route-seg .seg-btn', '自动');
  s = await probe();
  check('route seg back to auto -> service ok', s.routeOn.join() === 'auto' && s.routeChip.cls.includes('ok'), s.routeChip.text);

  // ============ 2. chat via local service ============
  const nChat = s.n;
  await sendChat('讲个笑话');
  const sawTyping = await waitFor('typing indicator', async () => (await probe()).msgs.some((m) => m.typing), 3000, 80).catch(() => false);
  check('typing indicator shown', !!sawTyping);
  const ownTag = (m) => m.tags.some((t) => t.cls.includes('ok') || /放歌间隙/.test(t.text));
  const notBoardTag = (m) => !m.tags.some((t) => t.text === '板子对话');
  await waitFor('chat reply', async () => {
    const p = await probe();
    return !p.msgs.some((m) => m.typing) && p.msgs.some((m) => m.role === 'bot' && m.text.length > 0 && ownTag(m) && notBoardTag(m));
  }, 45000);
  s = await probe();
  const joke = [...s.msgs].reverse().find((m) => m.role === 'bot' && ownTag(m) && notBoardTag(m));
  check('service chat: user+bot bubbles', s.msgs.some((m) => m.role === 'user' && m.text === '讲个笑话' && m.tags.length === 0) && !!joke && joke.text.length > 0, joke && joke.text);
  check('service chat: delivered tag ok', !!joke && joke.tags.some((t) => t.cls.includes('ok') && /已交给小千千|放歌间隙/.test(t.text)), JSON.stringify(joke && joke.tags));
  check('service chat: replay audio button', !!joke && joke.replay && joke.replayLabel.includes('听语音') && joke.avatar === 'avatar_face.png', joke && joke.replayLabel);
  await shot('02_desktop_chat.png');
  await sleep(3800);
  s = await probe();
  const jokeHead = joke.text.slice(0, 10);
  const dupUser = s.msgs.filter((m) => m.role === 'user' && m.text === '讲个笑话').length;
  const dupBot = s.msgs.filter((m) => m.role === 'bot' && m.text.startsWith(jokeHead)).length;
  check('board history sync does not duplicate own turn', dupUser === 1 && dupBot === 1, 'user=' + dupUser + ' bot=' + dupBot + ' n=' + s.n);
  await waitQueued0();

  // ============ 3. 控制聊天 tab ============
  await clickTab('控制聊天');
  await sleep(400);
  s = await probe();
  check('control tab active, views swapped', s.tabOn.join() === 'control' && s.viewControl && !s.viewChat, JSON.stringify(s.tabOn));
  check('control: ctrl-state chip online', s.ctrlState.includes('板子在线'), s.ctrlState);
  check('control: board-note online', s.boardNote.includes('板子在线'), s.boardNote);
  check('control: song list rendered', s.songCount >= 3, 'songs=' + s.songCount);
  check('control: lan url shown', /^http:\/\/\d+\.\d+\.\d+\.\d+:8000$/.test(s.lanUrl), s.lanUrl);
  check('control: desktop no horizontal overflow', s.overflowX <= 0, 'overflowX=' + s.overflowX);
  await shot('03_desktop_control.png');

  // --- lamp via control button + board log ---
  const wantOff = s.pills.lamp.includes('亮');
  const lampWord = wantOff ? '关灯' : '开灯';
  const expLamp = wantOff ? '台灯 关' : '台灯 亮';
  await clickBtn('.cmd-btn', lampWord);
  await waitFor('lamp pill update', async () => { const p = await probe(); return p.pills.lamp === expLamp && p.logs.length === 1 && p.logs[0].tag !== '发送中…'; }, 45000);
  s = await probe();
  check('control lamp: board-log entry with reply', s.logs[0].text === lampWord && /已下发到小千千|已交给小千千/.test(s.logs[0].tag) && s.logs[0].reply.startsWith('小千千：') && !s.emptyLog, JSON.stringify(s.logs[0]));
  check('control lamp: state button highlighted', s.btnsOn.includes(lampWord), JSON.stringify(s.btnsOn));
  await waitQueued0();

  // --- board-sent LLM chat (给板子发消息) ---
  await sendBoard('夸夸我');
  await waitFor('board-log LLM reply', async () => { const p = await probe(); const l = p.logs[p.logs.length - 1]; return p.logs.length === 2 && l.text === '夸夸我' && l.reply.startsWith('小千千：') && l.reply.length > 5; }, 45000);
  s = await probe();
  const boardReply = s.logs[1].reply.replace(/^小千千：/, '');
  check('board message: log shows 小千千 reply', /已交给小千千念出来|放歌间隙/.test(s.logs[1].tag) && boardReply.length > 0, s.logs[1].tag + ' | ' + boardReply);
  await waitQueued0();

  // --- sleep / wake via control buttons ---
  await clickBtn('.cmd-btn', '去睡觉');
  await waitFor('sleeping state', async () => { const p = await probe(); return p.pills.mode === '睡觉中' && p.cta.includes('叫醒她') && p.ctrlState.includes('睡觉中'); }, 45000);
  s = await probe();
  check('control sleep: wake button cta + sleeping button on', s.btnsOn.includes('去睡觉') && s.cta.includes('叫醒她'), JSON.stringify(s.btnsOn));
  check('control sleep: log entry', s.logs.length === 3 && s.logs[2].text === '先去睡觉' && /已下发到小千千|已交给小千千/.test(s.logs[2].tag), JSON.stringify(s.logs[2]));
  await waitQueued0();
  await clickBtn('.cmd-btn', '叫醒她');
  await waitFor('awake state', async () => { const p = await probe(); return p.pills.mode !== '睡觉中' && p.cta.length === 0 && p.logs.length === 4 && p.logs[3].tag !== '发送中…'; }, 45000);
  s = await probe();
  check('control wake: log entry with reply', s.logs[3].text === '醒醒' && /已下发到小千千|已交给小千千/.test(s.logs[3].tag), JSON.stringify(s.logs[3]));
  await waitQueued0();

  // --- music controls ---
  await clickBtn('.song-btn', '牢大');
  await waitFor('song playing', async () => { const p = await probe(); return p.pills.mode === '放歌中' && p.playing.startsWith('正在播放') && p.playing.includes('牢大'); }, 60000);
  s = await probe();
  check('control music: song highlighted + now playing', s.songsOn.includes('牢大') && s.playing.includes('牢大') && s.ctrlState.includes('放歌中'), s.playing + ' | ' + s.ctrlState);
  await sleep(1200);
  await shot('04_desktop_control_playing.png');

  await clickBtn('.cmd-btn', '下一首');
  await waitFor('next song', async () => { const p = await probe(); return p.pills.mode === '放歌中' && p.playing.startsWith('正在播放') && !p.playing.includes('牢大'); }, 45000);
  s = await probe();
  const nextSong = s.songsOn[0];
  check('control music: next song switched', !!nextSong && nextSong !== '牢大' && s.playing.includes(nextSong), nextSong + ' / ' + s.playing);
  await sleep(500);
  s = await probe();
  const lastLog = s.logs[s.logs.length - 1];
  check('control music: playing-time log tag', lastLog.text === '下一首' && lastLog.tag.includes('放歌间隙'), JSON.stringify(lastLog));

  await clickBtn('.cmd-btn', '大声点');
  await waitFor('vol up pill', async () => (await probe()).pills.vol === '音量 偏大', 60000, 400);
  await clickBtn('.cmd-btn', '小声点');
  await waitFor('vol normal pill', async () => (await probe()).pills.vol === '音量 正常', 60000, 400);
  check('control music: volume synced with board', true, '偏大 -> 正常');

  await clickBtn('.cmd-btn', '停止播放');
  await waitFor('stopped', async () => { const p = await probe(); return p.pills.mode === '待机中' && p.playing === '未在放歌' && p.songsOn.length === 0; }, 60000, 400);
  check('control music: stopped', true);
  await waitQueued0();

  // --- back to chat tab: board voice conversation got live-synced ---
  await clickTab('线上聊天');
  const boardHead = boardReply.slice(0, 8);
  await waitFor('board turns synced into chat', async () => { const p = await probe(); return p.msgs.some((m) => m.role === 'user' && m.text === '夸夸我' && m.tags.some((t) => t.text === '板子听到')) && p.msgs.some((m) => m.role === 'bot' && m.text.startsWith(boardHead) && m.tags.some((t) => t.text === '板子对话')); }, 8000);
  await sleep(3600);
  s = await probe();
  const uBoard = s.msgs.filter((m) => m.role === 'user' && m.text === '夸夸我');
  const bBoard = s.msgs.filter((m) => m.role === 'bot' && m.text.startsWith(boardHead));
  check('board sync: single user + bot pair with board tags', uBoard.length === 1 && bBoard.length === 1 && uBoard[0].tags.some((t) => t.cls.includes('board')) && bBoard[0].tags.some((t) => t.cls.includes('board')), 'u=' + uBoard.length + ' b=' + bBoard.length);
  check('chat still has own turn (no dup) after sync', s.msgs.filter((m) => m.role === 'user' && m.text === '讲个笑话').length === 1 && s.msgs.filter((m) => m.role === 'bot' && m.text.startsWith(jokeHead)).length === 1, 'n=' + s.n);
  await shot('05_desktop_chat_synced.png');

  // ============ 4. reload restores history + tab ============
  await S('Page.navigate', { url: BASE + '/' });
  await waitFor('reload status', async () => { const p = await probe(); return p.pills.online.includes('在线') && p.msgs.length >= 4; }, 15000);
  await sleep(500);
  s = await probe();
  check('reload keeps chat tab', s.tabOn.join() === 'chat' && s.viewChat);
  check('history restored after reload', s.msgs.some((m) => m.text === '讲个笑话') && s.msgs.some((m) => m.text.startsWith(jokeHead)) && s.msgs.some((m) => m.text === '夸夸我') && s.msgs.some((m) => m.text.startsWith(boardHead)), 'n=' + s.n);

  // ============ 5. mobile layout ============
  await S('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
  await sleep(700);
  s = await probe();
  const gridCols = await ev(`(() => getComputedStyle(document.getElementById('view-chat')).gridTemplateColumns)()`);
  check('mobile chat: single column, no overflow', s.overflowX <= 0 && !gridCols.includes(' '), 'cols=' + gridCols + ' overflowX=' + s.overflowX);
  const tabsBox = await ev(`(() => { const r = document.getElementById('tabs').getBoundingClientRect(); return {w: Math.round(r.width), h: Math.round(r.height), vw: window.innerWidth}; })()`);
  check('mobile: tabs visible and wide', tabsBox.w > 250 && tabsBox.h > 30 && tabsBox.w <= tabsBox.vw, JSON.stringify(tabsBox));
  await ev(`(() => { const c = document.getElementById('chat'); c.scrollTop = c.scrollHeight; return 1; })()`);
  await sleep(400);
  await shot('06_mobile_chat.png');
  await clickTab('控制聊天');
  await sleep(500);
  s = await probe();
  check('mobile control: no overflow, view visible', s.overflowX <= 0 && s.viewControl && !s.viewChat, 'overflowX=' + s.overflowX);
  await shot('07_mobile_control.png');
  await S('Emulation.clearDeviceMetricsOverride');
  await sleep(400);
  await clickTab('线上聊天');
  s = await probe();
  check('back to desktop viewport', s.vw >= 1400, 'vw=' + s.vw);

  // ============ 6. 阿里云直连 from file:// without the service ============
  await S('Page.navigate', { url: FILE_PAGE });
  await waitFor('offline detection on file://', async () => { const p = await probe(); return p.pills.online === '服务未启动' && p.viewChat; }, 15000);
  await sleep(600);
  s = await probe();
  check('file://: offline state shown', s.pills.online === '服务未启动' && s.pills.mode === '未连接' && s.pills.lamp === '台灯 —' && s.badges.service === false && s.badges.board === false, JSON.stringify(s.pills));
  check('file://: route chip suggests cloud', s.routeChip.cls.includes('warn') && s.routeChip.text.includes('云直连'), s.routeChip.text);
  check('file://: chat usable, stage line updated', s.msgs.length === 1 && s.msgs[0].role === 'bot' && s.stageLine.includes('服务'), s.stageLine);
  const imgsFile = await ev(`(() => [...document.querySelectorAll('img')].map(i => ({src: i.getAttribute('src'), ok: i.complete && i.naturalWidth > 0})))()`);
  check('file://: relative images loaded', imgsFile.length >= 4 && imgsFile.every((i) => i.ok), JSON.stringify(imgsFile));
  await shot('08_file_offline.png');

  // control view offline hint
  await clickTab('控制聊天');
  s = await probe();
  check('file://: control view shows offline hints', s.ctrlState.includes('未启动') && s.boardNote.includes('未启动') && s.songCount === 0, s.ctrlState + ' | ' + s.boardNote);
  await sendBoard('开灯');
  await sleep(300);
  s = await probe();
  check('file://: board message rejected politely offline', s.logs.length === 1 && s.logs[0].tag.includes('服务没启动'), JSON.stringify(s.logs[0]));
  await clickTab('线上聊天');

  // configure cloud key via modal (dummy key only)
  await ev(`(() => document.getElementById('btn-cloud').click() || 1)()`);
  await sleep(200);
  s = await probe();
  check('cloud modal opens', s.modalHidden === false);
  await ev(`(() => { document.getElementById('cloud-key').value = 'sk-test-dummy-1234'; document.getElementById('cloud-save').click(); return 1; })()`);
  await sleep(250);
  s = await probe();
  const storedKey = await ev(`(() => localStorage.getItem('xqq_cloud_key'))()`);
  check('cloud key saved to localStorage only', storedKey === 'sk-test-dummy-1234' && s.modalHidden === true, 'stored=' + (storedKey ? 'yes' : 'no'));
  check('cloud route auto-activated', s.routeChip.cls.includes('cloud') && s.routeChip.text.includes('阿里云直连') && s.badges.cloud === true, s.routeChip.text);
  check('cloud save notice shown', s.msgs[s.msgs.length - 1].role === 'sys' && s.msgs[s.msgs.length - 1].text.includes('云直连设置已保存'), s.msgs[s.msgs.length - 1].text);
  const keyNotInSource = await ev(`(() => !document.documentElement.outerHTML.includes('sk-test-dummy') && ![...document.scripts].some(s => /sk-[a-zA-Z0-9]{8,}/.test(s.textContent || '')))()`);
  check('no api key embedded in page source', keyNotInSource === true);

  // mock DashScope + speechSynthesis and chat through the cloud route
  await ev(`(() => {
    window.__cloudCalls = [];
    window.__cloudReply = '哼，这种问题也拿来问本小姐？听好了，就这一次。';
    window.__cloudMode = 'ok';
    if (!window.__origFetch) window.__origFetch = window.fetch.bind(window);
    window.fetch = async function (url, opts) {
      const u = String(url);
      if (u.indexOf('dashscope.aliyuncs.com') >= 0) {
        window.__cloudCalls.push({ url: u, method: (opts && opts.method) || 'GET', headers: (opts && opts.headers) || {}, body: opts && opts.body });
        await new Promise((r) => setTimeout(r, 350));
        if (window.__cloudMode === 'fail401') {
          return new Response(JSON.stringify({ error: { message: 'Invalid API Key' } }), { status: 401, headers: { 'Content-Type': 'application/json' } });
        }
        return new Response(JSON.stringify({ choices: [{ message: { content: window.__cloudReply } }] }), { status: 200, headers: { 'Content-Type': 'application/json' } });
      }
      return window.__origFetch(url, opts);
    };
    window.__spoken = [];
    try {
      Object.defineProperty(window, 'speechSynthesis', { configurable: true, value: { speak(u) { window.__spoken.push(u.text); }, cancel() {}, getVoices() { return []; } } });
      window.SpeechSynthesisUtterance = function (t) { this.text = t; };
    } catch (e) { window.__speechErr = String(e); }
    return 1;
  })()`);
  const nCloud = s.n;
  await sendChat('你好呀');
  const sawCloudTyping = await waitFor('cloud typing', async () => (await probe()).msgs.some((m) => m.typing), 3000, 60).catch(() => false);
  check('cloud: typing indicator shown', !!sawCloudTyping);
  await waitFor('cloud reply', async () => { const p = await probe(); const last = p.msgs[p.msgs.length - 1]; return p.n >= nCloud + 2 && last.role === 'bot' && !last.typing && last.text.includes('本小姐'); }, 8000);
  s = await probe();
  const cloudBot = s.msgs[s.msgs.length - 1];
  check('cloud chat: reply bubble + user bubble', s.msgs[s.msgs.length - 2].text === '你好呀' && cloudBot.text.includes('本小姐'), cloudBot.text);
  check('cloud chat: cloud meta tag', cloudBot.tags.some((t) => t.cls.includes('cloud') && t.text.includes('阿里云直连') && t.text.includes('qwen-plus-character')), JSON.stringify(cloudBot.tags));
  check('cloud chat: 朗读 button', cloudBot.replay && cloudBot.replayLabel.includes('朗读'), cloudBot.replayLabel);
  const cloudInfo = await ev(`(() => ({ calls: window.__cloudCalls, spoken: window.__spoken, speechErr: window.__speechErr || '', hist: localStorage.getItem('xqq_cloud_hist') }))()`);
  const call = cloudInfo.calls[0] || { headers: {}, body: '' };
  let reqBody = {};
  try { reqBody = JSON.parse(call.body || '{}'); } catch (e) {}
  check('cloud request: endpoint + bearer key + model + temperature', cloudInfo.calls.length === 1 && call.url === 'https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions' && call.method === 'POST' && (call.headers['Authorization'] || call.headers['authorization']) === 'Bearer sk-test-dummy-1234' && reqBody.model === 'qwen-plus-character' && reqBody.temperature === 0.85, JSON.stringify({ url: call.url, auth: !!(call.headers['Authorization'] || call.headers['authorization']), model: reqBody.model }));
  const sysMsgs = (reqBody.messages || []).filter((m) => m.role === 'system');
  const userMsgs = (reqBody.messages || []).filter((m) => m.role === 'user');
  check('cloud request: persona + cloud caps + user turn', sysMsgs.length === 2 && sysMsgs[0].content.includes('千问大小姐') && sysMsgs[1].content.includes('云直连') && userMsgs.length === 1 && userMsgs[0].content === '你好呀', 'sys=' + sysMsgs.length + ' users=' + userMsgs.length);
  let histArr = [];
  try { histArr = JSON.parse(cloudInfo.hist || '[]'); } catch (e) {}
  check('cloud history saved to localStorage', histArr.length === 2 && histArr[0].content === '你好呀' && histArr[1].content.includes('本小姐'), 'len=' + histArr.length);
  check('cloud reply auto-spoken via browser TTS', cloudInfo.spoken.includes(cloudBot.text), JSON.stringify(cloudInfo.spoken));
  await shot('09_file_cloud_chat.png');

  // persistence across reload (no mock needed for history render)
  await S('Page.navigate', { url: FILE_PAGE });
  await waitFor('cloud history restored', async () => { const p = await probe(); return p.pills.online === '服务未启动' && p.msgs.length >= 2 && p.msgs.some((m) => m.text === '你好呀') && p.msgs.some((m) => m.text.includes('本小姐')); }, 15000);
  s = await probe();
  check('file:// reload: cloud history restored + route cloud', s.msgs.some((m) => m.text === '你好呀') && s.routeChip.cls.includes('cloud'), 'n=' + s.n);
  check('file:// reload: no greeting mixed into saved history', !s.msgs.some((m) => m.text.includes('用户，居然追到网页上来了')), JSON.stringify(s.msgs.map((m) => m.text.slice(0, 12))));

  // 401 handling
  await ev(`(() => {
    window.__cloudCalls = [];
    window.__cloudMode = 'fail401';
    window.__spoken = [];
    window.__origFetch = window.__origFetch || window.fetch.bind(window);
    window.fetch = async function (url, opts) {
      const u = String(url);
      if (u.indexOf('dashscope.aliyuncs.com') >= 0) {
        window.__cloudCalls.push({ url: u, headers: (opts && opts.headers) || {}, body: opts && opts.body });
        return new Response(JSON.stringify({ error: { message: 'Invalid API Key' } }), { status: 401, headers: { 'Content-Type': 'application/json' } });
      }
      return window.__origFetch(url, opts);
    };
    try {
      Object.defineProperty(window, 'speechSynthesis', { configurable: true, value: { speak(u) { window.__spoken.push(u.text); }, cancel() {}, getVoices() { return []; } } });
      window.SpeechSynthesisUtterance = function (t) { this.text = t; };
    } catch (e) {}
    return 1;
  })()`);
  const n401 = s.n;
  await sendChat('再问一次');
  await waitFor('401 hint', async () => { const p = await probe(); return p.n >= n401 + 2 && p.msgs.some((m) => m.role === 'sys' && m.text.includes('API Key 无效')); }, 8000);
  s = await probe();
  const histAfter401 = await ev(`(() => localStorage.getItem('xqq_cloud_hist'))()`);
  check('cloud 401: friendly hint, failed turn not saved', /API Key 无效|没有权限/.test(s.msgs[s.msgs.length - 1].text) && s.msgs[s.msgs.length - 1].role === 'sys' && JSON.parse(histAfter401 || '[]').length === 2, s.msgs[s.msgs.length - 1].text);
  await shot('10_file_cloud_401.png');

  // reset clears cloud history
  await clickBtn('.ghost-btn', '清空对话');
  await waitFor('cloud reset done', async () => { const p = await probe(); return p.msgs.length === 2 && p.msgs[0].role === 'sys' && p.msgs[0].text.includes('已清空') && p.msgs[1].role === 'bot'; }, 8000);
  s = await probe();
  const histAfterReset = await ev(`(() => localStorage.getItem('xqq_cloud_hist'))()`);
  check('cloud reset: localStorage history cleared + greeting', histAfterReset === null && s.msgs[1].text.includes('用户'), 'hist=' + histAfterReset);

  // clear key -> route warn again, send opens modal
  await ev(`(() => document.getElementById('btn-cloud').click() || 1)()`);
  await sleep(200);
  await clickBtn('#cloud-clear', '清除本机 Key');
  s = await probe();
  const keyAfterClear = await ev(`(() => localStorage.getItem('xqq_cloud_key'))()`);
  check('cloud clear: key removed, chip warns', keyAfterClear === null && s.routeChip.cls.includes('warn') && s.routeChip.text.includes('API Key'), s.routeChip.text);
  await ev(`(() => document.getElementById('cloud-close').click() || 1)()`);
  await sleep(200);
  const nNoKey = s.n;
  await sendChat('没有钥匙测试');
  await sleep(400);
  s = await probe();
  check('cloud no key: hint bubble + modal auto-opens', s.modalHidden === false && s.msgs.some((m) => m.role === 'sys' && m.text.includes('API Key') && m.text.includes('云直连设置')) && s.msgs.slice(nNoKey).some((m) => m.role === 'user' && m.text === '没有钥匙测试'), JSON.stringify(s.msgs.slice(nNoKey).map((m) => m.role + ':' + m.text)) + ' modalHidden=' + s.modalHidden);
  await shot('11_file_no_key.png');
  await ev(`(() => document.getElementById('cloud-close').click() || 1)()`);

  // ============ 7. back to service: final reset + restore board state ============
  await S('Page.navigate', { url: BASE + '/' });
  await waitFor('final load', async () => { const p = await probe(); return p.pills.online.includes('在线') && p.viewChat; }, 15000);
  await sleep(600);
  s = await probe();
  if (s.pills.lamp.includes('亮')) {
    await clickTab('控制聊天');
    await clickBtn('.cmd-btn', '关灯');
    await waitFor('lamp restored off', async () => (await probe()).pills.lamp === '台灯 关', 45000);
    await waitQueued0();
    await clickTab('线上聊天');
  }
  await clickBtn('.ghost-btn', '清空对话');
  await waitFor('service reset done', async () => { const p = await probe(); return p.msgs.length === 2 && p.msgs[0].role === 'sys' && p.msgs[0].text.includes('已清空'); }, 10000);
  const hist = await (await fetch(BASE + '/history')).json();
  check('service reset clears shared history', (hist.messages || []).length === 0, JSON.stringify(hist));
  await sleep(400);
  await shot('12_desktop_after_reset.png');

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
