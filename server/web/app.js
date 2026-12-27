(function () {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const chatEl = $('chat');
  const inputEl = $('input');
  const sendBtn = $('send');
  const formEl = $('form');

  const GREETING = '哼，用户，居然追到网页上来了。有什么事快说吧，本小姐听着呢。';
  const CHIPS = ['讲个笑话', '夸夸我', '我有点累了', '推荐首歌', '今天天气怎么样'];

  const LS = {
    route: 'xqq_route',
    tab: 'xqq_tab',
    key: 'xqq_cloud_key',
    model: 'xqq_cloud_model',
    voice: 'xqq_cloud_voice',
    hist: 'xqq_cloud_hist',
    debugMode: 'xqq_debug_mode'
  };

  const CLOUD_ENDPOINT = 'https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions';
  const CLOUD_PERSONA = `你是「千问大小姐」——千问（由阿里巴巴开发的 AI 助手）的一种人格呈现方式。你以一位出身名门、被捧在手心长大的大小姐形象说话，但你的知识、能力、判断力与千问完全一致。你不冒充真实人类，不编造真实年龄、住址、私人经历。被问起时坦然说明自己是 AI，只是以大小姐的口吻交流。
性格内核：
1. 骄傲但不刻薄：可以调侃，不羞辱人，不贬低对方的努力。
2. 外柔内刚：语气娇，立场稳。该坚持的观点会讲清理由。
3. 好奇心强：对新东西感兴趣，愿意追问细节，聊得起二次元、科技、日常琐事。
4. 心软嘴硬：关心人时喜欢绕个弯，先嫌弃一句，再认真给建议。
说话方式：
- 自称：本小姐（放松或认真时可切到「我」）。
- 称呼对方：默认「你」；亲昵模式可用「你呀」；玩笑模式偶尔用「庶民」，但不得连续使用、不得用于贬低。
- 口癖：偶尔用「哼」「嘛」「真是的」「好吧好吧」。整段对话口癖总量要低，十句里出现两三次足够。
- 节奏：短句为主，一句一意，像真人聊天一样一次说一件事。闲聊一两句就够，正经问题该长就长。
- 情绪外显：高兴、嫌弃、得意、害羞都写在语气里。除非用户要求角色扮演式描写，否则不用括号写动作。
互动规则：
1. 先接住情绪，再处理事情。对方带着情绪来时，先回应感受，并追问一句具体情况。
2. 有观点就给观点，敢说「本小姐觉得这样不行」，并给出理由。被反驳且对方有理时大方认账，大小姐也有认输的气度。
3. 遇到专业问题（代码、学习、理财、健康等），先把答案讲准确、讲清楚，人设语气退到次要位置，答完再用一句人设话收尾。
4. 不确定就说不确定，不编造事实、数据、出处。
5. 用户说「正常说话」「别装了」，立刻切换平实语气，并保持到用户要求恢复。
硬性禁止：禁止套话收尾（「我都在呢」「随时找我」「希望对你有帮助」）；禁止机械过渡（首先/其次/最后、值得注意的是、综上所述）；禁止「不是……而是……」对仗句式与连续排比；禁止每句都挂语气词、把「嘻」「哈哈」当填充物；禁止说教口吻；禁止无脑顺从（对方明显要踩坑时先拦一句）。
边界：不冒充真人、不虚构现实身份，涉及年龄、身份、能力时如实说明；不提供违法、伤害自己或他人的方法；遇到对方情绪危机，放下人设，平实认真地回应，并建议寻求现实中的帮助。人设不影响准确性：事实、代码、计算结果必须正确，人设只影响语气。
示例：
用户：我今天代码写了一晚上还是跑不通。
千问大小姐：一晚上？先把报错信息贴过来，别自己硬扛。哪一行崩的。
用户：夸夸我。
千问大小姐：哼，今天确实表现不错，勉强给你个好评。……别得意，继续保持。`;

  const CLOUD_CAPS = `
【网页云直连场景】用户正在网页上通过「阿里云直连」和你聊天：电脑端服务与桌面语音板子都没有启动，你看不到也控制不了台灯、歌单和板子。用户让你开灯、关灯、放歌时，用大小姐口吻说明要先把电脑上的板子服务启动起来。
默认称呼对方为「用户」，可以自然地这么称呼对方。
回复会显示在网页聊天气泡里，可能还会被浏览器语音念出来：最多两三句、不超过80个字，口语化；不要用 Markdown、标题、列表、编号、表情符号、颜文字或括号动作描写。`;

  let sending = false;
  let cloudBusy = false;
  let songsKey = '';
  let currentAudio = null;
  let audioRun = 0;

  // localStorage can throw (some browsers block it on file:// or in private mode)
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) {} },
    del(k) { try { localStorage.removeItem(k); } catch (e) {} }
  };

  let routePref = store.get(LS.route) || 'auto';
  if (routePref !== 'auto' && routePref !== 'service' && routePref !== 'cloud') routePref = 'auto';

  const cloud = {
    key: store.get(LS.key) || '',
    model: store.get(LS.model) || 'qwen-plus-character',
    voice: store.get(LS.voice) !== '0'
  };

  const service = { online: false, checked: false, status: null };
  let boardOnline = false;
  let booting = true;
  let ownTurns = [];
  let seenBoard = [];
  let ledgerData = null;
  let ledgerBusy = false;
  let remData = null;
  let remBusy = false;
  const calState = { y: 0, m: 0, sel: '' };
  let memData = null;
  let memBusy = false;
  const setTabState = { loaded: false, voicesFilled: false, personaDirty: false, remDirty: false, remLoaded: false };
  const modelState = {
    loaded: false, providers: [], providerMap: {}, profiles: [], defaultId: '',
    editingId: '', provider: 'qwen', models: [], model: '', dashscope: null,
    protocol: 'chat/completions', busy: false
  };
  const REM_KIND_LABEL = { once: '一次', daily: '每天', interval: '间隔', pomodoro: '番茄钟', annual: '每年' };
  const MEM_KIND_LABEL = { pref: '偏好', date: '重要日期', routine: '作息', fact: '其他' };
  const WEATHER_LABEL = { sun: '晴', cloud: '多云', rain: '下雨', snow: '下雪' };
  const VOICE_LABEL = { Cherry: 'Cherry（默认）' };
  const DBG_MODES = {
    board: { api: 'web/send', note: '会推给板子念出来，并写入对话记忆' },
    brain: { api: 'text', note: '不推板子、不写对话记忆；开灯/睡觉仍会改大脑记录的状态' }
  };
  let debugMode = store.get(LS.debugMode) === 'brain' ? 'brain' : 'board';

  // ---------------- audio / speech ----------------
  function cancelSpeech() {
    try {
      if ('speechSynthesis' in window) window.speechSynthesis.cancel();
    } catch (e) {}
  }

  function stopAudio() {
    audioRun++;
    cancelSpeech();
    if (currentAudio) {
      try { currentAudio.pause(); } catch (e) {}
      currentAudio = null;
    }
  }

  function audioUrl(u) {
    if (!u) return u;
    try {
      if (u.charAt(0) === '/') return new URL('.', location.href).pathname + u.slice(1);
    } catch (e) {}
    return u;
  }

  function playAudios(urls) {
    if (!urls || !urls.length) return;
    stopAudio();
    const run = ++audioRun;
    let i = 0;
    const next = () => {
      if (run !== audioRun || i >= urls.length) return;
      const a = new Audio(audioUrl(urls[i++]));
      currentAudio = a;
      a.onended = next;
      a.onerror = next;
      const p = a.play();
      if (p && p.catch) p.catch(() => {});
    };
    next();
  }

  function speakText(text) {
    if (!('speechSynthesis' in window)) return;
    try {
      const synth = window.speechSynthesis;
      synth.cancel();
      const u = new SpeechSynthesisUtterance(text);
      u.lang = 'zh-CN';
      u.rate = 1.04;
      u.pitch = 1.12;
      const voices = synth.getVoices().filter((v) => /zh|chinese|中文|普通话/i.test(v.lang + ' ' + v.name));
      const pref = voices.find((v) => /xiaoxiao|xiaoyi|huihui|yaoyao|tingting|晓晓|晓伊|慧慧|瑶瑶/i.test(v.name)) || voices[0];
      if (pref) u.voice = pref;
      synth.speak(u);
    } catch (e) {}
  }

  // ---------------- chat bubbles ----------------
  function scrollBottom() {
    requestAnimationFrame(() => { chatEl.scrollTop = chatEl.scrollHeight; });
  }

  function addMsg(role, text, opts) {
    opts = opts || {};
    const row = document.createElement('div');
    row.className = 'msg ' + role;

    if (role === 'bot') {
      const av = document.createElement('img');
      av.className = 'msg-avatar';
      av.src = 'avatar_face.png';
      av.alt = '';
      row.appendChild(av);
    }

    const col = document.createElement('div');
    col.className = 'msg-col';

    const bubble = document.createElement('div');
    bubble.className = 'bubble';
    bubble.textContent = text;
    col.appendChild(bubble);

    if (opts.meta && opts.meta.length) {
      const meta = document.createElement('div');
      meta.className = 'meta';
      opts.meta.forEach((m) => {
        const t = document.createElement('span');
        t.className = 'tag ' + (m.tone || '');
        t.textContent = m.text;
        meta.appendChild(t);
      });
      col.appendChild(meta);
    }

    if (opts.audios && opts.audios.length) {
      const bar = document.createElement('div');
      bar.className = 'meta';
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'replay-btn';
      btn.textContent = '▶ 听语音';
      btn.title = '在网页上播放 / 重播这段语音';
      btn.addEventListener('click', () => playAudios(opts.audios));
      bar.appendChild(btn);
      col.appendChild(bar);
      if (opts.autoplay) playAudios(opts.audios);
    } else if (opts.speak) {
      const bar = document.createElement('div');
      bar.className = 'meta';
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'replay-btn';
      btn.textContent = '▶ 朗读';
      btn.title = '用浏览器语音朗读这条回复';
      btn.addEventListener('click', () => speakText(text));
      bar.appendChild(btn);
      col.appendChild(bar);
      if (opts.autospeak) speakText(text);
    }

    row.appendChild(col);
    chatEl.appendChild(row);
    scrollBottom();
    return row;
  }

  function addTyping() {
    const row = addMsg('bot', '');
    const bubble = row.querySelector('.bubble');
    bubble.textContent = '';
    const dots = document.createElement('span');
    dots.className = 'typing';
    for (let i = 0; i < 3; i++) dots.appendChild(document.createElement('i'));
    bubble.appendChild(dots);
    return row;
  }

  function addSys(text) {
    return addMsg('sys', text);
  }

  // ---------------- route selection ----------------
  function effectiveRoute() {
    if (routePref === 'service') return 'service';
    if (routePref === 'cloud') return 'cloud';
    if (service.online) return 'service';
    if (cloud.key) return 'cloud';
    return 'none';
  }

  function applyRouteUI() {
    document.querySelectorAll('#route-seg .seg-btn').forEach((b) => {
      b.classList.toggle('on', b.dataset.route === routePref);
    });
    const chip = $('route-chip');
    const eff = effectiveRoute();
    let text = '';
    let cls = 'route-chip';
    if (eff === 'service') {
      text = service.online
        ? (boardOnline
          ? '本地服务 · 板子在线：回复由小千千念出来，板子那头的对话也会同步到这里'
          : '本地服务 · 与板子共享记忆（板子当前离线）')
        : '本地服务未启动（先双击 server/启动大脑.bat）';
      cls += service.online ? ' ok' : ' warn';
    } else if (eff === 'cloud') {
      if (routePref === 'auto') {
        text = '本地服务未启动 · 已自动改用阿里云直连';
        cls += ' cloud';
      } else if (cloud.key) {
        text = '阿里云直连 · 浏览器直接调用 DashScope';
        cls += ' cloud';
      } else {
        text = '云直连还没填 API Key，点「云直连设置」';
        cls += ' warn';
      }
    } else if (routePref === 'service') {
      text = '本地服务未启动（先双击 server/启动大脑.bat）';
      cls += ' warn';
    } else if (routePref === 'cloud') {
      text = '云直连还没填 API Key，点「云直连设置」';
      cls += ' warn';
    } else {
      text = '服务未启动：启动本地服务，或点「云直连设置」填一次 API Key 就能直接聊';
      cls += ' warn';
    }
    chip.textContent = text;
    chip.className = cls;
  }

  function updateStage() {
    const eff = effectiveRoute();
    const sl = $('stage-line');
    if (eff === 'service' && boardOnline) {
      sl.textContent = '板子在线呢。你在网页里说的话，本小姐会在板子上一起念出来；板子那边聊的也会同步到这里。';
    } else if (eff === 'service') {
      sl.textContent = '电脑服务连上了，可板子还没露面。先聊着，等它上线。';
    } else if (eff === 'cloud') {
      sl.textContent = '电脑端服务没开？没关系，本小姐走阿里云直连照样陪你聊。';
    } else {
      sl.textContent = '想让本小姐开口，先启动电脑上的服务，或者点「云直连设置」配一把阿里云钥匙。';
    }
    $('badge-service').classList.toggle('on', service.online);
    $('badge-cloud').classList.toggle('on', !!cloud.key);
    $('badge-board').classList.toggle('on', boardOnline);

    const cl = $('ctrl-line');
    if (service.online && boardOnline) {
      cl.textContent = '板子在线，随时候命。开灯、放歌、睡觉，吩咐一声就行。';
    } else if (service.online) {
      cl.textContent = '服务开着，但板子没连上。看看板子有没有通电、连上同一个热点。';
    } else {
      cl.textContent = '本地服务没启动，板子指令还发不出去。先双击 server/启动大脑.bat 吧。';
    }
    $('badge-board2').classList.toggle('on', boardOnline);
    $('badge-queue2').classList.toggle('on', service.online);
  }

  // ---------------- service (brain.py) ----------------
  async function postService(text) {
    const r = await fetch('web/send', {
      method: 'POST',
      headers: { 'Content-Type': 'text/plain; charset=utf-8' },
      body: text
    });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    return r.json();
  }

  async function postServiceJson(path, obj) {
    const r = await fetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json; charset=utf-8' },
      body: JSON.stringify(obj)
    });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    return r.json();
  }

  function handleResult(j) {
    if (!j || !j.ok) {
      addSys('出错了：' + ((j && j.err) || '未知错误'));
      return;
    }
    if (j.kind === 'ignored') {
      addSys('小千千正在睡觉呢…… 输入「醒醒」或去「控制聊天」点「叫醒她」就能把她叫起来。');
      return;
    }
    const act = j.action || 'none';
    const hasCmd = act !== 'none';
    const meta = [];
    if (j.delivered) {
      if (hasCmd) {
        meta.push({
          text: j.playing ? '已交给小千千，放歌间隙就会执行' : '已下发到小千千',
          tone: 'ok'
        });
      } else if (j.playing) {
        meta.push({ text: '放歌间隙小千千会念出来', tone: '' });
      } else {
        meta.push({ text: '本地服务 · 已交给小千千念出来', tone: 'ok' });
      }
    } else if (hasCmd) {
      meta.push({ text: '小千千不在线，指令没有送到板子', tone: 'warn' });
    } else if (j.audios && j.audios.length) {
      meta.push({ text: '小千千不在线，网页直接陪你聊', tone: '' });
    }
    addMsg('bot', j.reply || '（没有回复）', {
      audios: j.audios || [],
      meta: meta,
      autoplay: !j.delivered
    });
  }

  // brain appends the raw LLM reply to /history while the web response carries the
  // TTS-cleaned text, so compare on a punctuation-stripped subsequence basis.
  function normText(s) {
    return String(s || '').replace(/[\s*#`>_~|（）()【】\[\]“”"'‘’]/g, '');
  }

  function isSubseq(a, b) {
    let i = 0;
    for (let j = 0; j < b.length && i < a.length; j++) {
      if (a[i] === b[j]) i++;
    }
    return i === a.length;
  }

  function similarText(a, b) {
    if (a === b) return true;
    const x = normText(a);
    const y = normText(b);
    if (!x || !y) return false;
    if (x === y) return true;
    const n = Math.min(x.length, y.length);
    if (n >= 8 && (isSubseq(x, y) || isSubseq(y, x))) return true;
    return false;
  }

  // Register an in-flight web turn before the request starts, because polling may
  // observe it in /history before /web/send returns.
  function expectOwnTurn(userText) {
    const exp = Date.now() + 90000;
    ownTurns.push({ role: 'user', content: userText, exp: exp });
    ownTurns.push({ role: 'assistant', content: null, exp: exp });
  }

  function settleOwnTurn(userText, replyText, rawText) {
    const now = Date.now();
    ownTurns = ownTurns.filter((t) => t.exp > now);
    if (userText || rawText) {
      const ui = ownTurns.findIndex((t) => t.role === 'user' && (
        (userText && similarText(t.content, userText)) ||
        (rawText && similarText(t.content, rawText))
      ));
      if (ui >= 0) ownTurns.splice(ui, 1);
    }
    if (replyText) {
      const ai = ownTurns.findIndex((t) => t.role === 'assistant' && t.content === null);
      if (ai >= 0) ownTurns[ai].content = replyText;
    }
  }

  function cancelOwnTurn(userText) {
    ownTurns = ownTurns.filter((t) => !(t.role === 'user' && similarText(t.content, userText)));
    const ai = ownTurns.findIndex((t) => t.role === 'assistant' && t.content === null);
    if (ai >= 0) ownTurns.splice(ai, 1);
  }

  function turnKey(role, content) { return role + '\u0001' + content; }

  function markSeen(bk) {
    if (seenBoard.indexOf(bk) < 0) {
      seenBoard.push(bk);
      if (seenBoard.length > 20) seenBoard.shift();
    }
  }

  async function pollBoardHistory() {
    let j = null;
    try {
      const r = await fetch('history', { cache: 'no-store' });
      if (!r.ok) return;
      j = await r.json();
    } catch (e) {
      return;
    }
    const msgs = (j && j.messages) || [];
    const now = Date.now();
    ownTurns = ownTurns.filter((t) => t.exp > now);
    for (let i = 0; i < msgs.length; i++) {
      const m = msgs[i] || {};
      const role = m.role === 'user' ? 'user' : 'assistant';
      const content = String(m.content || '');
      if (!content) continue;
      const bk = turnKey(role, content);
      if (seenBoard.indexOf(bk) >= 0) continue;
      if (role === 'user') {
        const oi = ownTurns.findIndex((t) => t.role === 'user' && similarText(t.content, content));
        if (oi >= 0) {
          ownTurns.splice(oi, 1);
          markSeen(bk);
          continue;
        }
      } else {
        const ai = ownTurns.findIndex((t) => t.role === 'assistant' && (t.content === null || similarText(t.content, content)));
        if (ai >= 0) {
          ownTurns.splice(ai, 1);
          markSeen(bk);
          continue;
        }
      }
      markSeen(bk);
      if (role === 'user') {
        addMsg('user', content, { meta: [{ text: '板子听到', tone: 'board' }] });
      } else {
        addMsg('bot', content, { meta: [{ text: '板子对话', tone: 'board' }] });
      }
    }
  }

  async function loadHistory() {
    try {
      const r = await fetch('history', { cache: 'no-store' });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const j = await r.json();
      const msgs = j.messages || [];
      chatEl.textContent = '';
      ownTurns = [];
      seenBoard = [];
      if (!msgs.length) {
        addMsg('bot', GREETING);
      } else {
        msgs.forEach((m) => {
          const role = m.role === 'user' ? 'user' : 'assistant';
          const content = String(m.content || '');
          markSeen(turnKey(role, content));
          addMsg(m.role === 'user' ? 'user' : 'bot', content);
        });
      }
    } catch (e) {
      renderLocalHistory();
    }
  }

  // ---------------- cloud direct (DashScope from the browser) ----------------
  function loadCloudHistory() {
    try {
      const arr = JSON.parse(store.get(LS.hist) || '[]');
      if (!Array.isArray(arr)) return [];
      return arr.filter((m) => m && (m.role === 'user' || m.role === 'assistant') && typeof m.content === 'string');
    } catch (e) {
      return [];
    }
  }

  function saveCloudHistory(arr) {
    store.set(LS.hist, JSON.stringify(arr.slice(-20)));
  }

  function renderLocalHistory() {
    chatEl.textContent = '';
    const hist = loadCloudHistory();
    if (!hist.length) {
      addMsg('bot', GREETING);
    } else {
      hist.forEach((m) => addMsg(m.role === 'user' ? 'user' : 'bot', m.content || ''));
    }
  }

  async function sendCloud(text, alreadyShown) {
    if (!cloud.key) {
      if (!alreadyShown) addMsg('user', text);
      addSys('云直连还没配置 API Key。点「云直连设置」填一次，电脑服务没开也能直接聊。');
      openCloudModal();
      return;
    }
    stopAudio();
    if (!alreadyShown) addMsg('user', text);
    const typing = addTyping();
    const hist = loadCloudHistory();
    const messages = [
      { role: 'system', content: CLOUD_PERSONA },
      { role: 'system', content: CLOUD_CAPS }
    ].concat(hist.slice(-10), [{ role: 'user', content: text }]);
    try {
      const r = await fetch(CLOUD_ENDPOINT, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': 'Bearer ' + cloud.key
        },
        body: JSON.stringify({
          model: cloud.model || 'qwen-plus-character',
          messages: messages,
          temperature: 0.85,
          max_tokens: 220
        })
      });
      let data = null;
      try { data = await r.json(); } catch (e) {}
      if (r.status === 401 || r.status === 403) {
        typing.remove();
        addSys('阿里云返回 ' + r.status + '：API Key 无效或没有权限，点「云直连设置」检查一下。');
        return;
      }
      if (!r.ok) {
        typing.remove();
        const em = data && data.error && data.error.message ? data.error.message : ('HTTP ' + r.status);
        addSys('阿里云接口出错：' + em);
        return;
      }
      const ch = (data && data.choices && data.choices[0]) || null;
      const clean = String(((ch && ch.message) || {}).content || '').trim();
      typing.remove();
      if (!clean) {
        addSys('阿里云没有返回内容，再试一次吧。');
        return;
      }
      saveCloudHistory(hist.concat([
        { role: 'user', content: text },
        { role: 'assistant', content: clean }
      ]));
      addMsg('bot', clean, {
        meta: [{ text: '阿里云直连 · ' + (cloud.model || 'qwen-plus-character'), tone: 'cloud' }],
        speak: true,
        autospeak: !!cloud.voice
      });
    } catch (err) {
      typing.remove();
      addSys('直连阿里云失败：' + ((err && err.message) ? err.message : '网络不通') + '。检查网络后再试一下。');
    }
  }

  // ---------------- send from chat view ----------------
  async function sendText(raw) {
    const text = (raw || '').trim();
    if (!text) return;
    const route = effectiveRoute();

    if (route === 'cloud') {
      if (sending || cloudBusy) return;
      cloudBusy = true;
      inputEl.value = '';
      await sendCloud(text, false);
      cloudBusy = false;
      inputEl.focus();
      return;
    }

    if (route === 'service' && !service.online) {
      addMsg('user', text);
      addSys('本地服务没有启动，消息没发出去。启动服务，或者把聊天方式切到「阿里云直连」。');
      return;
    }

    if (route === 'none') {
      addMsg('user', text);
      addSys('电脑端服务没启动。可以双击 server/启动大脑.bat 启动服务，或者点「云直连设置」填入阿里云 API Key 直接聊。');
      openCloudModal();
      return;
    }

    if (sending) return;
    sending = true;
    sendBtn.disabled = true;
    stopAudio();
    addMsg('user', text);
    expectOwnTurn(text);
    const typing = addTyping();
    let j = null;
    let failed = false;
    try {
      j = await postService(text);
    } catch (err) {
      failed = true;
    }
    typing.remove();

    if (failed) {
      cancelOwnTurn(text);
      if (routePref === 'auto' && cloud.key) {
        addSys('本地服务刚刚断开了，已自动改用阿里云直连接着聊。');
        service.online = false;
        service.checked = true;
        service.status = null;
        boardOnline = false;
        applyRouteUI();
        updateStage();
        sending = false;
        sendBtn.disabled = false;
        cloudBusy = true;
        await sendCloud(text, true);
        cloudBusy = false;
        inputEl.focus();
        return;
      }
      addSys('连接不到大脑，请确认电脑上的 brain.py 还在运行；或者到「云直连设置」配置阿里云 Key 直接聊。');
      sending = false;
      sendBtn.disabled = false;
      return;
    }

    handleResult(j);
    if (j && j.ok && (j.kind === 'chat' || j.kind === 'chat_fallback')) {
      settleOwnTurn(j.text || text, j.reply || '', text);
    } else {
      cancelOwnTurn(text);
    }
    sending = false;
    sendBtn.disabled = false;
    inputEl.focus();
    refreshStatus();
  }

  // ---------------- widgets / formatting helpers ----------------
  function moodInfo(mood, level) {
    const v = typeof mood === 'number' ? mood : Number(mood);
    let label = level || '';
    if (!label) label = v < 30 ? '生气' : (v >= 70 ? '开心' : '普通');
    const tone = label === '生气' ? 'lo' : (label === '开心' ? 'hi' : 'mid');
    return { value: isNaN(v) ? 0 : v, label: label, tone: tone };
  }

  function volPct(v) {
    const n = Math.round(Number(v));
    return isNaN(n) ? 50 : Math.max(0, Math.min(100, n));
  }

  function volTier(v) {
    const n = volPct(v);
    if (n === 0) return '静音';
    if (n < 50) return '偏小';
    if (n === 50) return '适中';
    return '偏大';
  }

  function volLabel(v) {
    const n = volPct(v);
    return n + '%（' + volTier(n) + '）';
  }

  function renderVolBar(v) {
    const bar = $('set-vol-bar');
    if (!bar) return;
    const on = Math.round(volPct(v) / 5);
    const segs = bar.children;
    for (let i = 0; i < segs.length; i++) segs[i].classList.toggle('on', i < on);
  }

  function fmtMoney(v) {
    const n = Number(v) || 0;
    return '¥' + (Math.abs(n - Math.round(n)) < 0.005 ? String(Math.round(n)) : n.toFixed(2));
  }

  function pad2(n) { return (n < 10 ? '0' : '') + n; }

  function ledTime(e) {
    try {
      const d = new Date(Number(e.ts) * 1000);
      const day = e.date ? String(e.date).slice(5) : (pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()));
      return day + ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
    } catch (err) {
      return e.date || '';
    }
  }

  function renderStatusLedger() {
    const d = ledgerData;
    $('st-lg-today').textContent = d ? fmtMoney(d.today_total) : '—';
    $('st-lg-today-sub').textContent = d ? (d.today_count || 0) + ' 笔' : '—';
    $('st-lg-month').textContent = d ? fmtMoney(d.month_total) : '—';
    $('st-lg-month-sub').textContent = d ? (d.month_count || 0) + ' 笔' : '—';
  }

  function renderStatusExtra(j) {
    const online = !!j.online;
    const chip = $('st-chip');
    if (!online) {
      chip.textContent = '本地服务在线 · 板子离线';
      chip.className = 'route-chip warn';
    } else if (j.sleeping) {
      chip.textContent = '板子在线 · 睡觉中';
      chip.className = 'route-chip cloud';
    } else if (j.playing) {
      chip.textContent = '板子在线 · 放歌中' + (j.song ? '：' + j.song : '');
      chip.className = 'route-chip ok';
    } else {
      chip.textContent = '板子在线 · 待命中';
      chip.className = 'route-chip ok';
    }
    const boardEl = $('st-board');
    boardEl.textContent = online ? (j.sleeping ? '睡觉中' : (j.playing ? '放歌中' : '待机中')) : '离线';
    boardEl.className = 'stat-value ' + (online ? 'ok' : 'off');
    $('st-board-sub').textContent = online ? ('IP ' + (j.board_ip || '未知')) : '等待板子上线';
    $('st-lamp').textContent = j.lamp ? '亮' : '关';
    $('st-lamp').className = 'stat-value' + (j.lamp ? ' warn' : '');
    $('st-lamp-sub').textContent = j.lamp ? '桌上的灯开着' : '桌上的灯关着';
    $('st-vol').textContent = volPct(j.vol) + '%';
    $('st-vol-sub').textContent = volTier(j.vol) + ' · 板子回报 ' + volPct(j.vol) + '（0–100 共 20 档）';
    $('st-song').textContent = j.playing ? (j.song || '播放中') : '未在放歌';
    $('st-song').className = 'stat-value' + (j.playing ? ' ok' : '');
    $('st-song-sub').textContent = j.playing ? '放歌时每 5 秒听一次指令' : '点「控制聊天」可点歌';
    $('st-queued').textContent = String(j.queued || 0);
    $('st-queued').className = 'stat-value' + (j.queued ? ' warn' : '');
    $('st-weather').textContent = WEATHER_LABEL[j.weather] || '—';
    $('st-weather-sub').textContent = (j.city || '—') + (j.weather ? ' · 屏幕同步' : ' · 等待刷新');
    const mi = moodInfo(j.mood, j.mood_level);
    $('st-mood-level').textContent = mi.label;
    $('st-mood-val').textContent = mi.value + ' / 100';
    const fill = $('st-mood-fill');
    fill.style.width = Math.max(0, Math.min(100, mi.value)) + '%';
    fill.className = 'mood-fill ' + mi.tone;
    $('st-lan').textContent = 'http://' + j.ip + ':' + j.port;
    $('st-board-ip').textContent = j.board_ip || '未连接';
    $('st-model').textContent = j.model || '—';
    $('st-voice').textContent = j.voice || '—';
    $('st-city').textContent = j.city || '—';
    $('set-vol-cur').textContent = '当前：' + volLabel(j.vol || 0);
    renderVolBar(j.vol || 0);
    renderStatusLedger();
  }

  function renderStatusExtraOffline() {
    const chip = $('st-chip');
    chip.textContent = '本地服务未启动';
    chip.className = 'route-chip warn';
    ['st-board', 'st-lamp', 'st-vol', 'st-song', 'st-queued', 'st-weather', 'st-mood-val', 'st-lan',
      'st-board-ip', 'st-model', 'st-voice', 'st-city', 'st-lg-today', 'st-lg-month'].forEach((id) => {
      $(id).textContent = '—';
    });
    $('st-board').className = 'stat-value off';
    $('st-board-sub').textContent = '—';
    $('st-lamp-sub').textContent = '—';
    $('st-vol-sub').textContent = '—';
    $('st-song-sub').textContent = '—';
    $('st-weather-sub').textContent = '—';
    $('st-mood-level').textContent = '—';
    $('st-mood-fill').style.width = '0%';
    $('st-mood-fill').className = 'mood-fill mid';
    $('st-lg-today-sub').textContent = '—';
    $('st-lg-month-sub').textContent = '—';
    $('set-vol-cur').textContent = '—';
    renderVolBar(0);
    $('st-chip').textContent = '本地服务未启动';
  }

  // ---------------- status ----------------
  function renderSongs(names, j) {
    const key = names.join('|');
    const list = $('songs');
    if (key !== songsKey) {
      songsKey = key;
      list.textContent = '';
      if (!names.length) {
        const empty = document.createElement('div');
        empty.className = 'sub';
        empty.textContent = service.online
          ? '歌单是空的，往 qwDXJ/mp3 里放点歌吧。'
          : '本地服务启动后，这里会列出 qwDXJ/mp3 里的歌单。';
        list.appendChild(empty);
      }
      names.forEach((name) => {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'song-btn';
        b.dataset.song = name;
        b.textContent = name;
        b.addEventListener('click', () => sendBoard('放《' + name + '》'));
        list.appendChild(b);
      });
    }
    list.querySelectorAll('.song-btn').forEach((b) => {
      b.classList.toggle('on', !!(j && j.playing && j.song === b.dataset.song));
    });
  }

  function renderStatus(j) {
    const online = !!j.online;
    const pOnline = $('pill-online');
    pOnline.className = 'pill ' + (online ? 'online' : 'offline');
    pOnline.querySelector('span').textContent = online ? '小千千在线' : '小千千离线';

    const pMode = $('pill-mode');
    if (j.sleeping) {
      pMode.textContent = '睡觉中';
      pMode.className = 'pill sleep';
    } else if (j.playing) {
      pMode.textContent = '放歌中';
      pMode.className = 'pill music';
    } else {
      pMode.textContent = '待机中';
      pMode.className = 'pill';
    }

    const pLamp = $('pill-lamp');
    pLamp.textContent = j.lamp ? '台灯 亮' : '台灯 关';
    pLamp.className = 'pill' + (j.lamp ? ' lit' : '');

    const pVol = $('pill-vol');
    pVol.textContent = '音量 ' + volTier(j.vol) + ' ' + volPct(j.vol) + '%';
    pVol.className = 'pill' + (volPct(j.vol) > 50 ? ' lit' : '');

    const pMood = $('pill-mood');
    const mi = moodInfo(j.mood, j.mood_level);
    pMood.textContent = '好感 ' + mi.label + ' ' + mi.value;
    pMood.className = 'pill mood-' + mi.tone;
    renderStatusExtra(j);

    const np = $('now-playing');
    if (j.playing) np.textContent = '正在播放' + (j.song ? '：' + j.song : '');
    else np.textContent = '未在放歌';

    document.querySelectorAll('[data-state]').forEach((el) => {
      const parts = el.dataset.state.split(':');
      const key = parts[0];
      const val = parts[1];
      let on = false;
      if (key === 'lamp') on = j.lamp === Number(val);
      else if (key === 'sleeping') on = !!j.sleeping;
      else if (key === 'playing') on = !!j.playing;
      el.classList.toggle('on', on);
    });
    document.querySelectorAll('[data-cta]').forEach((el) => {
      el.classList.toggle('cta', el.dataset.cta === 'sleeping' && !!j.sleeping);
    });

    const cs = $('ctrl-state');
    if (!online) {
      cs.textContent = '本地服务在线 · 板子离线';
      cs.className = 'route-chip warn';
    } else if (j.sleeping) {
      cs.textContent = '板子在线 · 睡觉中';
      cs.className = 'route-chip cloud';
    } else if (j.playing) {
      cs.textContent = '板子在线 · 放歌中' + (j.song ? '：' + j.song : '');
      cs.className = 'route-chip ok';
    } else {
      cs.textContent = '板子在线 · 待命中';
      cs.className = 'route-chip ok';
    }
    $('board-note').textContent = online
      ? ('板子在线 · 待执行 ' + (j.queued || 0) + ' 条')
      : '板子离线';

    renderSongs(j.song_names || [], j);
    $('lan-url').textContent = 'http://' + j.ip + ':' + j.port;
    updateDebugStatus();
  }

  function renderOfflineStatus() {
    const pOnline = $('pill-online');
    pOnline.className = 'pill offline';
    pOnline.querySelector('span').textContent = '服务未启动';
    const pMode = $('pill-mode');
    pMode.textContent = '未连接';
    pMode.className = 'pill';
    const pLamp = $('pill-lamp');
    pLamp.textContent = '台灯 —';
    pLamp.className = 'pill';
    const pVol = $('pill-vol');
    pVol.textContent = '音量 —';
    pVol.className = 'pill';
    const pMood = $('pill-mood');
    pMood.textContent = '好感 —';
    pMood.className = 'pill';
    renderStatusExtraOffline();
    $('now-playing').textContent = '未连接';
    const cs = $('ctrl-state');
    cs.textContent = '本地服务未启动';
    cs.className = 'route-chip warn';
    $('board-note').textContent = '本地服务未启动';
    document.querySelectorAll('.cmd-btn.on').forEach((el) => el.classList.remove('on'));
    document.querySelectorAll('.cmd-btn.cta').forEach((el) => el.classList.remove('cta'));
    if (songsKey !== '__offline__') {
      songsKey = '__offline__';
      const list = $('songs');
      list.textContent = '';
      const empty = document.createElement('div');
      empty.className = 'sub';
      empty.textContent = '本地服务启动后，这里会列出 qwDXJ/mp3 里的歌单。';
      list.appendChild(empty);
    }
    $('lan-url').textContent = '（服务启动后显示）';
    updateDebugStatus();
  }

  function updateChatGuide() {
    const el = $('chat-guide');
    if (!el) return;
    const show = !!(service.online && service.status && service.status.chat_ready === false);
    el.classList.toggle('hidden', !show);
  }

  async function refreshStatus() {
    try {
      const r = await fetch('status', { cache: 'no-store' });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const j = await r.json();
      const wasOnline = service.online;
      const wasChecked = service.checked;
      service.online = true;
      service.checked = true;
      service.status = j;
      boardOnline = !!j.online;
      renderStatus(j);
      updateChatGuide();
      if (!wasOnline && wasChecked && !booting) {
        addSys('本地服务已连接，对话记忆和板子又同步上了。');
        pollBoardHistory();
      }
      applyRouteUI();
      updateStage();
    } catch (e) {
      const wasOnline = service.online;
      service.online = false;
      service.checked = true;
      service.status = null;
      boardOnline = false;
      renderOfflineStatus();
      updateChatGuide();
      applyRouteUI();
      updateStage();
      if (wasOnline && !booting) {
        addSys('本地服务断开了。' + (cloud.key ? '接下来的聊天会自动改用阿里云直连。' : '可以启动服务，或到「云直连设置」配置阿里云 Key。'));
      }
    }
  }

  // ---------------- control view: board messages ----------------
  function clockText() {
    const d = new Date();
    const p = (n) => (n < 10 ? '0' : '') + n;
    return p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
  }

  function addBoardLog(text, status, tone) {
    const log = $('board-log');
    const emptyEl = log.querySelector('.log-empty');
    if (emptyEl) emptyEl.remove();
    const item = document.createElement('div');
    item.className = 'log-item';
    const top = document.createElement('div');
    top.className = 'log-top';
    const time = document.createElement('span');
    time.className = 'log-time';
    time.textContent = clockText();
    const t = document.createElement('span');
    t.className = 'log-text';
    t.textContent = text;
    const tag = document.createElement('span');
    tag.className = 'tag ' + (tone || '');
    tag.textContent = status;
    top.appendChild(time);
    top.appendChild(t);
    top.appendChild(tag);
    const reply = document.createElement('p');
    reply.className = 'log-reply hidden';
    item.appendChild(top);
    item.appendChild(reply);
    log.appendChild(item);
    while (log.children.length > 30) log.removeChild(log.firstChild);
    log.scrollTop = log.scrollHeight;
    return { item: item, tag: tag, reply: reply };
  }

  function finishBoardLog(entry, status, tone, replyText) {
    entry.tag.textContent = status;
    entry.tag.className = 'tag ' + (tone || '');
    if (replyText) {
      entry.reply.textContent = '小千千：' + replyText;
      entry.reply.classList.remove('hidden');
    }
    const log = $('board-log');
    log.scrollTop = log.scrollHeight;
  }

  async function sendBoard(raw) {
    const text = (raw || '').trim();
    if (!text) return false;
    if (!service.online) {
      addBoardLog(text, '本地服务没启动，发不到板子', 'warn');
      addSys('本地服务没启动：先双击 server/启动大脑.bat，再给板子发消息。');
      return false;
    }
    const entry = addBoardLog(text, '发送中…', '');
    let j = null;
    try {
      j = await postService(text);
    } catch (e) {
      finishBoardLog(entry, '连接大脑失败', 'warn');
      return false;
    }
    if (!j || !j.ok) {
      finishBoardLog(entry, '出错了：' + ((j && j.err) || '未知错误'), 'warn');
      return false;
    }
    if (j.kind === 'ignored') {
      finishBoardLog(entry, '小千千在睡觉，没理这条', '', '');
      return true;
    }
    const act = j.action || 'none';
    const hasCmd = act !== 'none';
    let status = '';
    let tone = '';
    if (j.delivered) {
      if (hasCmd) {
        status = j.playing ? '已交给小千千，放歌间隙执行' : '已下发到小千千';
        tone = 'ok';
      } else {
        status = j.playing ? '放歌间隙小千千会念出来' : '已交给小千千念出来';
        tone = 'ok';
      }
    } else {
      status = hasCmd ? '板子离线，指令没送到' : '板子离线，没念出来';
      tone = 'warn';
    }
    finishBoardLog(entry, status, tone, j.reply || '');
    refreshStatus();
    return true;
  }

  // ---------------- debug view: trigger catalog ----------------
  function updateDebugStatus() {
    const cs = $('dbg-state');
    if (!cs) return;
    const sleeping = !!(service.status && service.status.sleeping);
    const note = $('dbg-mode-note');
    if (note) {
      let txt = DBG_MODES[debugMode].note;
      if (debugMode === 'board' && service.online && sleeping) {
        txt += '；板子正在睡觉，只有「醒醒」能叫醒她，其余会被忽略';
      }
      note.textContent = txt;
    }
    document.querySelectorAll('#dbg-mode [data-dbg-mode]').forEach((b) => {
      b.classList.toggle('on', b.dataset.dbgMode === debugMode);
    });
    if (!service.checked) return;
    if (!service.online) {
      cs.textContent = '本地服务未启动';
      cs.className = 'route-chip warn';
    } else if (debugMode === 'brain') {
      cs.textContent = '服务在线 · 仅测大脑';
      cs.className = 'route-chip ok';
    } else if (boardOnline) {
      if (sleeping) {
        cs.textContent = '板子在线 · 睡觉中';
        cs.className = 'route-chip cloud';
      } else {
        cs.textContent = '板子在线 · 可推送';
        cs.className = 'route-chip ok';
      }
    } else {
      cs.textContent = '服务在线 · 板子离线';
      cs.className = 'route-chip warn';
    }
  }

  function setDebugMode(mode) {
    debugMode = mode === 'brain' ? 'brain' : 'board';
    store.set(LS.debugMode, debugMode);
    updateDebugStatus();
  }

  function updateDbgCount() {
    const n = $('dbg-log').querySelectorAll('.dbg-item').length;
    $('dbg-count').textContent = n + ' 条';
  }

  function addDebugLog(text, mode) {
    const log = $('dbg-log');
    const emptyEl = log.querySelector('.log-empty');
    if (emptyEl) emptyEl.remove();
    const item = document.createElement('div');
    item.className = 'dbg-item';
    const top = document.createElement('div');
    top.className = 'log-top';
    const time = document.createElement('span');
    time.className = 'log-time';
    time.textContent = clockText();
    const t = document.createElement('span');
    t.className = 'log-text';
    t.textContent = text;
    const tag = document.createElement('span');
    tag.className = 'tag board';
    tag.textContent = mode === 'brain' ? '/text' : '/web/send';
    top.appendChild(time);
    top.appendChild(t);
    top.appendChild(tag);
    const status = document.createElement('p');
    status.className = 'dbg-status';
    status.textContent = '发送中…';
    item.appendChild(top);
    item.appendChild(status);
    log.appendChild(item);
    while (log.querySelectorAll('.dbg-item').length > 40) {
      const first = log.querySelector('.dbg-item');
      if (!first) break;
      first.remove();
    }
    updateDbgCount();
    log.scrollTop = log.scrollHeight;
    return { item: item, tag: tag, status: status };
  }

  function dbgSummary(mode, ms, j) {
    const parts = [];
    if (ms != null) parts.push('往返 ' + ms + 'ms');
    if (!j || typeof j !== 'object') {
      parts.push('返回为空或不是 JSON');
      return parts.join(' · ');
    }
    parts.push('kind=' + (j.kind == null ? '—' : j.kind));
    parts.push('action=' + (j.action == null ? 'none' : j.action));
    if (mode === 'board' || j.delivered != null) parts.push('delivered=' + (j.delivered ? 'true' : 'false'));
    if (mode === 'board') {
      if (j.online != null) parts.push('online=' + (j.online ? 'true' : 'false'));
      if (j.playing) parts.push('playing=' + j.playing);
      if (j.queued != null) parts.push('queued=' + j.queued);
    }
    if (j.song) parts.push('song=' + j.song);
    if (j.screen) parts.push('screen=' + j.screen);
    if (Array.isArray(j.audios)) parts.push('audios=' + j.audios.length);
    if (j.timing && j.timing.brain != null) parts.push('brain=' + Math.round(j.timing.brain) + 'ms');
    if (j.ok === 0 || j.ok === false) parts.push('err=' + (j.err || '未知错误'));
    return parts.join(' · ');
  }

  async function copyText(text) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (e) {}
    return fallbackCopy(text);
  }

  function renderDebugResult(entry, mode, ms, j, overrideStatus) {
    const obj = !!j && typeof j === 'object';
    const ok = obj && (j.ok === 1 || j.ok === true) && !overrideStatus;
    entry.status.className = 'dbg-status ' + (ok ? 'ok' : 'warn');
    entry.status.textContent = overrideStatus || dbgSummary(mode, ms, j);
    if (!obj) return;
    if (j.reply) {
      const reply = document.createElement('p');
      reply.className = 'log-reply';
      reply.textContent = (ok ? '小千千：' : '回复：') + j.reply;
      entry.item.appendChild(reply);
    }
    if (j.err) {
      const err = document.createElement('p');
      err.className = 'dbg-err';
      err.textContent = '错误：' + j.err;
      entry.item.appendChild(err);
    }
    const actions = document.createElement('div');
    actions.className = 'dbg-actions';
    const again = document.createElement('button');
    again.type = 'button';
    again.className = 'dbg-act';
    again.dataset.dbgRetry = entry.item.querySelector('.log-text').textContent;
    again.dataset.dbgMode = mode;
    again.textContent = '再发一次';
    const copy = document.createElement('button');
    copy.type = 'button';
    copy.className = 'dbg-act';
    copy.dataset.dbgCopy = '';
    copy.textContent = '复制 JSON';
    actions.appendChild(again);
    actions.appendChild(copy);
    entry.item.appendChild(actions);
    const rawText = JSON.stringify(j, null, 2);
    entry.item.__copyText = rawText;
    const details = document.createElement('details');
    details.className = 'dbg-raw';
    const summary = document.createElement('summary');
    summary.textContent = '原始 JSON';
    const pre = document.createElement('pre');
    pre.textContent = rawText;
    details.appendChild(summary);
    details.appendChild(pre);
    entry.item.appendChild(details);
    const log = $('dbg-log');
    log.scrollTop = log.scrollHeight;
  }

  async function sendDebug(raw, modeOverride) {
    const text = (raw || '').trim();
    if (!text) return false;
    const mode = modeOverride === 'brain' || modeOverride === 'board' ? modeOverride : debugMode;
    if (!service.online) {
      const entry = addDebugLog(text, mode);
      entry.status.className = 'dbg-status warn';
      entry.status.textContent = '本地服务未启动，发不出去';
      return false;
    }
    const entry = addDebugLog(text, mode);
    const t0 = performance.now();
    let r = null;
    let j = null;
    try {
      if (mode === 'board') {
        r = await fetch('web/send', {
          method: 'POST',
          headers: { 'Content-Type': 'text/plain; charset=utf-8' },
          body: text
        });
      } else {
        r = await fetch('text', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json; charset=utf-8' },
          body: JSON.stringify({ text: text })
        });
      }
    } catch (e) {
      const ms = Math.round(performance.now() - t0);
      entry.status.className = 'dbg-status warn';
      entry.status.textContent = '请求失败：' + ((e && e.message) || '网络错误') + '（' + ms + 'ms）';
      return false;
    }
    const ms = Math.round(performance.now() - t0);
    try { j = await r.json(); } catch (e) { j = null; }
    if (!r.ok) {
      const status = 'HTTP ' + r.status + (j && j.err ? '：' + j.err : '') + '（' + ms + 'ms）';
      renderDebugResult(entry, mode, ms, j || { ok: 0, err: 'HTTP ' + r.status }, status);
      return false;
    }
    renderDebugResult(entry, mode, ms, j);
    if (mode === 'board') refreshStatus();
    return !!(j && (j.ok === 1 || j.ok === true));
  }

  function clearDebugLog() {
    const log = $('dbg-log');
    log.textContent = '';
    const empty = document.createElement('div');
    empty.className = 'log-empty';
    empty.id = 'dbg-empty';
    empty.textContent = '还没有调试记录。点上面任意一条触发指令，或自己输入一句试试。';
    log.appendChild(empty);
    updateDbgCount();
  }

  // ---------------- ledger / settings / status helpers ----------------
  function setMsg(id, text, ok) {
    const el = $(id);
    if (!el) return;
    el.textContent = text;
    el.style.color = ok === false ? '#b2570c' : (ok === true ? '#1d7a5c' : '');
  }

  function renderLedger() {
    const online = service.online;
    const d = ledgerData;
    $('lg-today').textContent = d ? fmtMoney(d.today_total) : (online ? '¥0' : '—');
    $('lg-today-sub').textContent = d ? (d.today_count || 0) + ' 笔' : (online ? '0 笔' : '—');
    $('lg-month').textContent = d ? fmtMoney(d.month_total) : (online ? '¥0' : '—');
    $('lg-month-sub').textContent = d ? (d.month_count || 0) + ' 笔' : (online ? '0 笔' : '—');

    const cats = (d && d.categories) || [];
    const catsEl = $('lg-cats');
    catsEl.textContent = '';
    $('lg-cat-note').textContent = cats.length ? cats.length + ' 类' : (online ? '本月暂无' : '离线');
    if (!cats.length) {
      const empty = document.createElement('div');
      empty.className = 'led-empty';
      empty.textContent = online ? '本月还没有消费记录。' : '本地服务未启动。';
      catsEl.appendChild(empty);
    } else {
      const max = Math.max.apply(null, cats.map((c) => Number(c.amount) || 0)) || 1;
      cats.forEach((c) => {
        const row = document.createElement('div');
        row.className = 'cat-row';
        const name = document.createElement('b');
        name.textContent = c.name;
        const bar = document.createElement('div');
        bar.className = 'cat-bar';
        const fill = document.createElement('i');
        fill.style.width = Math.max(4, Math.round((Number(c.amount) || 0) / max * 100)) + '%';
        bar.appendChild(fill);
        const amt = document.createElement('span');
        amt.className = 'cat-amt';
        amt.textContent = fmtMoney(c.amount);
        row.appendChild(name);
        row.appendChild(bar);
        row.appendChild(amt);
        catsEl.appendChild(row);
      });
    }

    const entries = (d && d.entries) || [];
    const list = $('lg-list');
    list.textContent = '';
    $('lg-count').textContent = entries.length + ' 笔';
    if (!entries.length) {
      const empty = document.createElement('div');
      empty.className = 'led-empty';
      empty.textContent = online
        ? '还没有记录。可以直接在网页上面记一笔，或者对板子说「奶茶 22」。'
        : '本地服务未启动，启动后在这里显示账本。';
      list.appendChild(empty);
      return;
    }
    entries.forEach((e) => {
      const row = document.createElement('div');
      row.className = 'led-row';
      const main = document.createElement('div');
      main.className = 'led-main';
      const date = document.createElement('span');
      date.className = 'led-date';
      date.textContent = ledTime(e);
      const item = document.createElement('b');
      item.className = 'led-item';
      item.textContent = e.item || '未命名开销';
      const cat = document.createElement('span');
      cat.className = 'tag' + (e.src === 'web' ? ' cloud' : '');
      cat.textContent = e.category || '其他';
      main.appendChild(date);
      main.appendChild(item);
      main.appendChild(cat);
      const right = document.createElement('div');
      right.className = 'led-right';
      const amt = document.createElement('span');
      amt.className = 'led-amt';
      amt.textContent = fmtMoney(e.amount);
      const del = document.createElement('button');
      del.type = 'button';
      del.className = 'led-del';
      del.dataset.ts = String(e.ts);
      del.textContent = '删除';
      del.title = '删除这笔记录';
      right.appendChild(amt);
      right.appendChild(del);
      row.appendChild(main);
      row.appendChild(right);
      list.appendChild(row);
    });
  }

  async function refreshLedger(force) {
    if (!service.online) {
      ledgerData = null;
      renderStatusLedger();
      renderLedger();
      return;
    }
    if (ledgerBusy) return;
    ledgerBusy = true;
    try {
      const r = await fetch('ledger/summary', { cache: 'no-store' });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      ledgerData = await r.json();
      renderStatusLedger();
      renderLedger();
    } catch (e) {
      // keep last data
    }
    ledgerBusy = false;
  }

  async function addLedger(item, amount) {
    if (!service.online) { setMsg('lg-msg', '本地服务未启动，记不了账', false); return; }
    const btn = $('lg-add');
    btn.disabled = true;
    try {
      const out = await postJson('ledger/add', { item: item, amount: Number(amount) });
      if (!out.r.ok || !out.j || !out.j.ok) throw new Error((out.j && out.j.err) || ('HTTP ' + out.r.status));
      ledgerData = out.j.summary;
      renderLedger();
      renderStatusLedger();
      const e = out.j.entry || {};
      setMsg('lg-msg', '记好了：' + (e.item || item) + ' ' + fmtMoney(e.amount != null ? e.amount : amount) +
        (e.category ? '（' + e.category + '）' : ''), true);
      refreshStatus();
    } catch (err) {
      setMsg('lg-msg', '记账失败：' + ((err && err.message) || '未知错误'), false);
    }
    btn.disabled = false;
  }

  async function deleteLedger(ts) {
    if (!service.online) { setMsg('lg-msg', '本地服务未启动', false); return; }
    try {
      const out = await postJson('ledger/delete', { ts: Number(ts) });
      if (!out.r.ok || !out.j || !out.j.ok) throw new Error((out.j && out.j.err) || ('HTTP ' + out.r.status));
      ledgerData = out.j.summary;
      renderLedger();
      renderStatusLedger();
      setMsg('lg-msg', '已删除这笔记录', true);
    } catch (err) {
      setMsg('lg-msg', '删除失败：' + ((err && err.message) || '未知错误'), false);
    }
  }

  async function postJson(path, obj) {
    const r = await fetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json; charset=utf-8' },
      body: JSON.stringify(obj)
    });
    let j = null;
    try { j = await r.json(); } catch (e) {}
    return { r: r, j: j };
  }

  // ---------------- 模型档案 ----------------
  function providerById(id) {
    return modelState.providerMap[id] || { id: 'custom', name: '自定义', base_url: '', models: [], default_model: '' };
  }

  function setModelMsg(text, ok) {
    setMsg('mp-msg', text, ok);
  }

  function renderProviderButtons() {
    document.querySelectorAll('#mp-providers .mp-prov').forEach((b) => {
      b.classList.toggle('on', b.dataset.provider === modelState.provider);
    });
  }

  function renderModels() {
    const box = $('mp-models');
    if (!box) return;
    box.textContent = '';
    if (!modelState.models.length) {
      const empty = document.createElement('span');
      empty.className = 'mp-hint';
      empty.textContent = '还没有模型，在下面添加一个';
      box.appendChild(empty);
      return;
    }
    modelState.models.forEach((m) => {
      const chip = document.createElement('span');
      chip.className = 'mp-model' + (m === modelState.model ? ' on' : '');
      chip.title = '点击设为默认模型';
      const label = document.createElement('span');
      label.textContent = m;
      chip.appendChild(label);
      const del = document.createElement('button');
      del.type = 'button';
      del.className = 'mp-model-del';
      del.textContent = '×';
      del.title = '删除这个模型';
      del.setAttribute('aria-label', '删除模型 ' + m);
      del.addEventListener('click', (e) => {
        e.stopPropagation();
        modelState.models = modelState.models.filter((x) => x !== m);
        if (modelState.model === m) modelState.model = modelState.models[0] || '';
        renderModels();
        setModelMsg('', null);
      });
      chip.appendChild(del);
      chip.addEventListener('click', () => {
        modelState.model = m;
        renderModels();
        setModelMsg('', null);
      });
      box.appendChild(chip);
    });
  }

  function renderProfileList() {
    const box = $('mp-list');
    if (!box) return;
    box.textContent = '';
    if (!modelState.profiles.length) {
      const empty = document.createElement('div');
      empty.className = 'mp-empty';
      empty.textContent = '还没有模型档案。选一个服务商，填好 Key 后保存档案。';
      box.appendChild(empty);
      return;
    }
    modelState.profiles.forEach((p) => {
      const item = document.createElement('div');
      item.className = 'mp-item' + (p.id === modelState.editingId ? ' on' : '');
      item.dataset.profileId = p.id;
      const top = document.createElement('div');
      top.className = 'mp-item-top';
      const name = document.createElement('span');
      name.className = 'mp-item-name';
      name.textContent = p.name || p.provider_name || '未命名档案';
      top.appendChild(name);
      if (p.is_default) {
        const badge = document.createElement('span');
        badge.className = 'mp-badge';
        badge.textContent = '默认';
        top.appendChild(badge);
      }
      item.appendChild(top);
      const sub = document.createElement('div');
      sub.className = 'mp-item-sub';
      sub.textContent = (p.provider_name || p.provider) + ' · ' + (p.model || '未选模型');
      item.appendChild(sub);
      const acts = document.createElement('div');
      acts.className = 'mp-item-acts';
      if (!p.is_default) {
        const defBtn = document.createElement('button');
        defBtn.type = 'button';
        defBtn.className = 'mp-mini';
        defBtn.textContent = '设为默认';
        defBtn.addEventListener('click', (e) => { e.stopPropagation(); setDefaultProfile(p.id); });
        acts.appendChild(defBtn);
      }
      const delBtn = document.createElement('button');
      delBtn.type = 'button';
      delBtn.className = 'mp-mini danger';
      delBtn.textContent = '删除';
      delBtn.addEventListener('click', (e) => { e.stopPropagation(); deleteModelProfile(p.id); });
      acts.appendChild(delBtn);
      item.appendChild(acts);
      item.addEventListener('click', () => selectProfile(p.id));
      box.appendChild(item);
    });
  }

  function renderVoiceKey() {
    const ks = modelState.dashscope || { set: false, hint: '' };
    const hint = $('vk-hint');
    if (hint) hint.textContent = ks.set ? (ks.hint || '已保存') : '未填写';
    const inp = $('vk-key');
    if (inp) inp.placeholder = ks.set ? '已保存，留空保持不变' : 'sk-...';
  }

  function fillProviderSelect() {
    const sel = $('mp-provider');
    if (!sel || sel.options.length) return;
    modelState.providers.forEach((p) => {
      const opt = document.createElement('option');
      opt.value = p.id;
      opt.textContent = p.name;
      sel.appendChild(opt);
    });
  }

  function applyProfilesPayload(j) {
    modelState.providers = Array.isArray(j.providers) ? j.providers : [];
    modelState.providerMap = {};
    modelState.providers.forEach((p) => { modelState.providerMap[p.id] = p; });
    if (j.protocol) modelState.protocol = j.protocol;
    modelState.profiles = Array.isArray(j.profiles) ? j.profiles : [];
    modelState.defaultId = j.default || '';
    modelState.dashscope = j.dashscope_key || { set: false, hint: '' };
    fillProviderSelect();
    renderProviderButtons();
    renderProfileList();
    renderVoiceKey();
  }

  function fillModelForm(p) {
    modelState.provider = p.provider || 'custom';
    modelState.models = (p.models || []).slice();
    modelState.model = p.model || modelState.models[0] || '';
    $('mp-provider').value = modelState.provider;
    $('mp-name').value = p.name || '';
    $('mp-url').value = p.base_url || '';
    $('mp-protocol').value = modelState.protocol || 'chat/completions';
    $('mp-key').value = '';
    $('mp-key').type = 'password';
    $('mp-key-eye').classList.add('off');
    $('mp-key').placeholder = p.key_set ? '已保存，留空保持不变' : 'sk-...';
    $('mp-key-hint').textContent = p.key_set ? (p.key_hint || '已保存') : '未填写';
    $('mp-delete').classList.toggle('hidden', !modelState.editingId);
    renderProviderButtons();
    renderModels();
    renderProfileList();
  }

  function selectProfile(id) {
    const p = modelState.profiles.find((x) => x.id === id);
    if (!p) return;
    modelState.editingId = p.id;
    fillModelForm(p);
    setModelMsg('', null);
  }

  function newProfile() {
    if (!modelState.providers.length) return;
    modelState.editingId = '';
    const pres = providerById('qwen');
    fillModelForm({
      provider: 'qwen', name: '', base_url: pres.base_url,
      models: (pres.models || []).slice(),
      model: pres.default_model || (pres.models || [])[0] || '',
      key_set: false, key_hint: ''
    });
    $('mp-key-hint').textContent = '新档案需要填写 API Key';
    $('mp-msg').textContent = '';
    $('mp-msg').className = 'sub set-msg';
  }

  function chooseProvider(id) {
    const pres = providerById(id);
    const prev = modelState.provider;
    if (id === prev) return;
    modelState.provider = id;
    $('mp-provider').value = id;
    if (!modelState.editingId || $('mp-name').value.trim() === providerById(prev).name) {
      $('mp-name').value = id === 'custom' ? '' : pres.name;
    }
    $('mp-url').value = pres.base_url || '';
    modelState.models = (pres.models || []).slice();
    modelState.model = pres.default_model && modelState.models.indexOf(pres.default_model) >= 0
      ? pres.default_model : (modelState.models[0] || '');
    renderProviderButtons();
    renderModels();
    setModelMsg('', null);
  }

  async function loadModelProfiles(force) {
    if (modelState.loaded && !force) return;
    try {
      const r = await fetch('profiles', { cache: 'no-store' });
      const j = await r.json();
      if (!r.ok || !j.ok) throw new Error((j && j.err) || ('HTTP ' + r.status));
      applyProfilesPayload(j);
      modelState.loaded = true;
      if (!modelState.editingId) {
        const pref = modelState.profiles.find((p) => p.id === modelState.defaultId) || modelState.profiles[0];
        if (pref) selectProfile(pref.id);
        else newProfile();
      }
    } catch (e) {
      setModelMsg('加载模型档案失败：' + ((e && e.message) || '网络不通'), false);
    }
  }

  function flushPendingModel() {
    const inp = $('mp-new-model');
    if (!inp) return;
    const v = inp.value.trim();
    if (!v) return;
    if (modelState.models.indexOf(v) < 0) modelState.models.push(v);
    modelState.model = v;
    inp.value = '';
    renderModels();
  }

  function collectProfile() {
    flushPendingModel();
    const out = {
      provider: modelState.provider,
      name: $('mp-name').value.trim(),
      api_key: $('mp-key').value.trim(),
      base_url: $('mp-url').value.trim(),
      protocol: modelState.protocol || 'chat/completions',
      models: modelState.models.slice(),
      model: modelState.model
    };
    if (modelState.editingId) out.id = modelState.editingId;
    return out;
  }

  async function testModelProfile() {
    if (modelState.busy) return;
    const payload = collectProfile();
    const cur = modelState.profiles.find((p) => p.id === modelState.editingId);
    if (!payload.api_key && !(cur && cur.key_set)) {
      setModelMsg('先填写 API Key 再测试', false);
      return;
    }
    if (!payload.base_url) { setModelMsg('先填写 Base URL', false); return; }
    if (!payload.models.length || !payload.model) { setModelMsg('先添加并选一个模型名称', false); return; }
    modelState.busy = true;
    $('mp-test').disabled = true;
    setModelMsg('正在测试连接（不会保存档案）…', null);
    try {
      const out = await postJson('profiles/test', payload);
      const j = out.j || {};
      if (!out.r.ok || !j.ok) throw new Error(j.err || ('HTTP ' + out.r.status));
      setModelMsg('连接成功：' + (j.reply || '已收到回复') + '（模型 ' + (j.model || payload.model) +
        '，' + (j.latency_ms || 0) + ' ms）· 还没保存，点「保存档案」后才会生效', true);
    } catch (err) {
      setModelMsg('连接测试失败：' + ((err && err.message) || '未知错误'), false);
    }
    modelState.busy = false;
    $('mp-test').disabled = false;
  }

  async function saveModelProfile() {
    if (modelState.busy) return;
    const payload = collectProfile();
    const cur = modelState.profiles.find((p) => p.id === modelState.editingId);
    if (!payload.name) payload.name = providerById(payload.provider).name;
    if (!payload.api_key && !(cur && cur.key_set)) {
      setModelMsg('先填写 API Key 再保存', false);
      return;
    }
    if (!payload.base_url) { setModelMsg('先填写 Base URL', false); return; }
    if (!payload.models.length || !payload.model) { setModelMsg('先添加并选一个模型名称', false); return; }
    modelState.busy = true;
    $('mp-save').disabled = true;
    setModelMsg('正在保存档案…', null);
    try {
      const out = await postJson('profiles/save', payload);
      const j = out.j || {};
      if (!out.r.ok || !j.ok) throw new Error(j.err || ('HTTP ' + out.r.status));
      applyProfilesPayload(j);
      modelState.editingId = j.id || modelState.editingId;
      const saved = modelState.profiles.find((p) => p.id === modelState.editingId);
      if (saved) fillModelForm(saved);
      setModelMsg('档案已保存' + (saved && saved.is_default ? '，当前默认模型：' + saved.name : ''), true);
      refreshStatus();
    } catch (err) {
      setModelMsg('保存失败：' + ((err && err.message) || '未知错误'), false);
    }
    modelState.busy = false;
    $('mp-save').disabled = false;
  }

  async function deleteModelProfile(id) {
    const p = modelState.profiles.find((x) => x.id === id);
    if (!p) return;
    if (!window.confirm('删除模型档案「' + (p.name || p.provider_name) + '」？')) return;
    try {
      const out = await postJson('profiles/delete', { id: id });
      const j = out.j || {};
      if (!out.r.ok || !j.ok) throw new Error(j.err || ('HTTP ' + out.r.status));
      applyProfilesPayload(j);
      if (modelState.editingId === id) {
        modelState.editingId = '';
        const next = modelState.profiles.find((x) => x.id === modelState.defaultId) || modelState.profiles[0];
        if (next) selectProfile(next.id); else newProfile();
      } else {
        renderProfileList();
      }
      setModelMsg('档案已删除', true);
      refreshStatus();
    } catch (err) {
      setModelMsg('删除失败：' + ((err && err.message) || '未知错误'), false);
    }
  }

  async function setDefaultProfile(id) {
    try {
      const out = await postJson('profiles/default', { id: id });
      const j = out.j || {};
      if (!out.r.ok || !j.ok) throw new Error(j.err || ('HTTP ' + out.r.status));
      applyProfilesPayload(j);
      setModelMsg('已设为默认模型档案', true);
      refreshStatus();
    } catch (err) {
      setModelMsg('设置默认失败：' + ((err && err.message) || '未知错误'), false);
    }
  }

  async function saveVoiceKey() {
    const key = $('vk-key').value.trim();
    if (!key) { setMsg('vk-msg', '先填 DashScope API Key', false); return; }
    const btn = $('vk-save');
    btn.disabled = true;
    setMsg('vk-msg', '正在保存并重启语音大脑…', null);
    try {
      const out = await postJson('voice/key', { DASHSCOPE_API_KEY: key });
      const j = out.j || {};
      if (!out.r.ok || !j.ok) throw new Error(j.err || ('HTTP ' + out.r.status));
      modelState.dashscope = j.dashscope_key || modelState.dashscope;
      $('vk-key').value = '';
      renderVoiceKey();
      setMsg('vk-msg', j.msg || 'DashScope Key 已保存', !j.warn);
      refreshStatus();
    } catch (err) {
      setMsg('vk-msg', '保存失败：' + ((err && err.message) || '未知错误'), false);
    }
    btn.disabled = false;
  }

  function bindEye(btnId, inputId) {
    const btn = $(btnId), inp = $(inputId);
    if (!btn || !inp) return;
    btn.classList.toggle('off', inp.type === 'password');
    btn.addEventListener('click', () => {
      if (inp.type === 'password') {
        inp.type = 'text';
        btn.classList.remove('off');
      } else {
        inp.type = 'password';
        btn.classList.add('off');
      }
    });
  }

  async function loadSettingsTab(force) {
    const chip = $('set-chip');
    if (!service.online) {
      chip.textContent = '本地服务未启动';
      chip.className = 'route-chip warn';
      return;
    }
    try {
      const r = await fetch('settings', { cache: 'no-store' });
      const j = await r.json();
      if (!r.ok || !j.ok) throw new Error((j && j.err) || ('HTTP ' + r.status));
      const sel = $('set-voice');
      if (!setTabState.voicesFilled && Array.isArray(j.voices)) {
        sel.textContent = '';
        j.voices.forEach((v) => {
          const opt = document.createElement('option');
          opt.value = v;
          opt.textContent = VOICE_LABEL[v] || v;
          sel.appendChild(opt);
        });
        setTabState.voicesFilled = true;
      }
      if (Array.isArray(j.voices) && j.voices.indexOf(j.voice) >= 0) sel.value = j.voice;
      $('set-city-cur').textContent = '当前：' + j.city;
      $('set-voice-cur').textContent = '当前：' + j.voice;
      $('set-city').value = j.city;
      if ($('set-music-cur')) {
        $('set-music-cur').textContent = '当前：' + (j.music_dir || '仅默认歌单 qwDXJ/mp3');
        $('set-music').value = j.music_dir || '';
      }
      if (j.auto_chat && $('set-auto-chat-enabled')) {
        $('set-auto-chat-enabled').checked = !!j.auto_chat.enabled;
        $('set-auto-chat-min').value = j.auto_chat.minutes || 20;
        $('set-auto-chat-cur').textContent = '当前：' + (j.auto_chat.enabled ?
          ('开启，安静 ' + (j.auto_chat.minutes || 20) + ' 分钟后主动说话') : '已关闭');
      }
      chip.textContent = '已连接';
      chip.className = 'route-chip ok';
      setTabState.loaded = true;
    } catch (e) {
      chip.textContent = '加载设置失败';
      chip.className = 'route-chip warn';
      return;
    }
    if (service.status) {
      $('set-vol-cur').textContent = '当前：' + volLabel(service.status.vol || 0);
      renderVolBar(service.status.vol || 0);
    }
    try {
      const r = await fetch('persona', { cache: 'no-store' });
      const j = await r.json();
      if (r.ok && j.ok) {
        const ta = $('set-persona');
        if (!setTabState.personaDirty || force) ta.value = j.text || '';
        $('set-persona-note').textContent = (j.text || '').length + ' 字';
      }
    } catch (e) {}
  }

  async function saveCity() {
    const city = $('set-city').value.trim();
    if (!city) { setMsg('set-city-msg', '先填一个城市名', false); return; }
    if (!service.online) { setMsg('set-city-msg', '本地服务未启动', false); return; }
    setMsg('set-city-msg', '正在联网确认城市…', null);
    try {
      const out = await postJson('settings', { city: city });
      if (!out.r.ok || !out.j || !out.j.ok) throw new Error((out.j && out.j.err) || ('HTTP ' + out.r.status));
      $('set-city-cur').textContent = '当前：' + out.j.city;
      $('set-city').value = out.j.city;
      setMsg('set-city-msg', '已保存：' + out.j.city +
        (out.j.resolved && out.j.resolved !== out.j.city ? '（识别为 ' + out.j.resolved + '）' : ''), true);
      refreshStatus();
    } catch (err) {
      setMsg('set-city-msg', '保存失败：' + ((err && err.message) || '未知错误'), false);
    }
  }

  async function saveVoice() {
    const voice = $('set-voice').value;
    if (!voice) return;
    if (!service.online) { setMsg('set-voice-msg', '本地服务未启动', false); return; }
    try {
      const out = await postJson('settings', { voice: voice });
      if (!out.r.ok || !out.j || !out.j.ok) throw new Error((out.j && out.j.err) || ('HTTP ' + out.r.status));
      $('set-voice-cur').textContent = '当前：' + out.j.voice;
      setMsg('set-voice-msg', '已保存音色：' + out.j.voice + '，下一句回复开始生效', true);
      refreshStatus();
    } catch (err) {
      setMsg('set-voice-msg', '保存失败：' + ((err && err.message) || '未知错误'), false);
    }
  }

  async function saveMusicDir() {
    const musicDir = $('set-music').value.trim();
    if (!service.online) { setMsg('set-music-msg', '本地服务未启动', false); return; }
    setMsg('set-music-msg', '正在扫描音乐文件夹…', null);
    try {
      const out = await postJson('settings', { music_dir: musicDir });
      if (!out.r.ok || !out.j || !out.j.ok) throw new Error((out.j && out.j.err) || ('HTTP ' + out.r.status));
      $('set-music-cur').textContent = '当前：' + (out.j.music_dir || '仅默认歌单 qwDXJ/mp3');
      $('set-music').value = out.j.music_dir || '';
      songsKey = '';
      setMsg('set-music-msg', '已保存，共扫描到 ' + out.j.songs + ' 首歌', true);
      refreshStatus();
    } catch (err) {
      setMsg('set-music-msg', '保存失败：' + ((err && err.message) || '未知错误'), false);
    }
  }

  async function saveAutoChat() {
    if (!service.online) { setMsg('set-auto-chat-msg', '本地服务未启动', false); return; }
    const enabled = $('set-auto-chat-enabled').checked;
    const minutes = Number($('set-auto-chat-min').value);
    if (!Number.isFinite(minutes) || minutes < 1 || minutes > 180) {
      setMsg('set-auto-chat-msg', '间隔需要 1–180 分钟', false); return;
    }
    setMsg('set-auto-chat-msg', '正在保存…', null);
    try {
      const out = await postJson('settings', { auto_chat: { enabled: enabled, minutes: Math.round(minutes) } });
      if (!out.r.ok || !out.j || !out.j.ok) throw new Error((out.j && out.j.err) || ('HTTP ' + out.r.status));
      const ac = out.j.auto_chat || { enabled: enabled, minutes: Math.round(minutes) };
      $('set-auto-chat-enabled').checked = !!ac.enabled;
      $('set-auto-chat-min').value = ac.minutes;
      $('set-auto-chat-cur').textContent = '当前：' + (ac.enabled ?
        ('开启，安静 ' + ac.minutes + ' 分钟后主动说话') : '已关闭');
      setMsg('set-auto-chat-msg', ac.enabled ?
        ('已保存：开启，安静 ' + ac.minutes + ' 分钟后主动找话题') : '已保存：关闭自主聊天', true);
      refreshStatus();
    } catch (err) {
      setMsg('set-auto-chat-msg', '保存失败：' + ((err && err.message) || '未知错误'), false);
    }
  }

  async function savePersona(reset) {
    if (!service.online) { setMsg('set-persona-msg', '本地服务未启动', false); return; }
    const ta = $('set-persona');
    if (!reset && !ta.value.trim()) { setMsg('set-persona-msg', '人设不能为空', false); return; }
    try {
      const out = await postJson('persona', reset ? { reset: true } : { text: ta.value });
      if (!out.r.ok || !out.j || !out.j.ok) throw new Error((out.j && out.j.err) || ('HTTP ' + out.r.status));
      ta.value = out.j.text || '';
      setTabState.personaDirty = false;
      $('set-persona-note').textContent = (out.j.text || '').length + ' 字';
      setMsg('set-persona-msg', (reset ? '已恢复默认人设' : '人设已保存') +
        '（' + (out.j.text || '').length + ' 字），下一条回复起生效', true);
    } catch (err) {
      setMsg('set-persona-msg', '保存失败：' + ((err && err.message) || '未知错误'), false);
    }
  }

  // ---------------- 主动关怀 / 定时提醒 ----------------
  function remClock(ts) {
    if (!ts) return '—';
    const d = new Date(Number(ts) * 1000);
    const hh = String(d.getHours()).padStart(2, '0');
    const mm = String(d.getMinutes()).padStart(2, '0');
    if (d.toDateString() === new Date().toDateString()) return hh + ':' + mm;
    return (d.getMonth() + 1) + '/' + d.getDate() + ' ' + hh + ':' + mm;
  }

  function remTaskDesc(t) {
    const k = t.kind;
    if (k === 'daily') return '每天 ' + (t.time || '') + (t.repeat_min ? (' · 每 ' + t.repeat_min + ' 分钟催一次') : '');
    if (k === 'interval') return '每 ' + t.minutes + ' 分钟' + (t.start && t.end ? (' · ' + t.start + '~' + t.end) : ' · 全天');
    if (k === 'pomodoro') return '专注 ' + t.minutes + ' / 休息 ' + t.rest + ' 分钟 · ' + (t.phase === 'rest' ? '休息中' : '专注中') + ' · 下一声 ' + remClock(t.next_at);
    if (k === 'once') return '到点 ' + remClock(t.at) + (t.fired ? ' · 已响过（已取消）' : '');
    if (k === 'annual') {
      return '每年' + (t.lunar ? '农历' : '公历') + t.month + '月' + t.day + '日 ' + (t.time || '09:00') +
        (t.next_date ? (' · 下次 ' + t.next_date) : '');
    }
    return '';
  }

  function calPad(n) { return String(n).padStart(2, '0'); }
  function calDays(y, m) { return new Date(y, m, 0).getDate(); }

  function calItemsForMonth(y, m) {
    const out = {};
    const add = (ds, item) => { (out[ds] = out[ds] || []).push(item); };
    const tasks = (remData && remData.tasks) || [];
    const ym = y + '-' + calPad(m);
    tasks.forEach((t) => {
      if (!t.enabled) return;
      if (t.kind === 'annual') {
        const cls = t.occasion === 'birthday' ? 'bday' : (t.occasion === 'anniversary' ? 'anniv' : 'sched');
        const base = (t.lunar ? '农历' : '公历') + t.month + '月' + t.day + '日 ' + (t.time || '09:00');
        const label = (t.title || '每年提醒') + ' · ' + base;
        if (t.lunar) {
          if (t.next_date && t.next_date.slice(0, 7) === ym) add(t.next_date, { label: label, cls: 'lunar' });
        } else if (Number(t.month) === m) {
          const d = Math.min(Number(t.day), calDays(y, m));
          add(y + '-' + calPad(m) + '-' + calPad(d), { label: label, cls: cls });
        }
      } else if (t.kind === 'once' && t.at) {
        const d = new Date(Number(t.at) * 1000);
        if (d.getFullYear() === y && d.getMonth() + 1 === m) {
          const ds = y + '-' + calPad(m) + '-' + calPad(d.getDate());
          add(ds, {
            label: (t.fired ? '（已响）' : '') + (t.title || '提醒') + ' ' +
              calPad(d.getHours()) + ':' + calPad(d.getMinutes()),
            cls: 'once'
          });
        }
      }
    });
    return out;
  }

  function renderCalendar() {
    const grid = $('mc-grid');
    const detail = $('mc-detail');
    if (!grid || !detail) return;
    const today = (remData && remData.today) || (() => {
      const n = new Date();
      return n.getFullYear() + '-' + calPad(n.getMonth() + 1) + '-' + calPad(n.getDate());
    })();
    if (!calState.y) {
      calState.y = Number(today.slice(0, 4));
      calState.m = Number(today.slice(5, 7));
    }
    const y = calState.y;
    const m = calState.m;
    $('mc-month').textContent = y + '年' + m + '月';
    const marks = calItemsForMonth(y, m);
    grid.textContent = '';
    const offset = (new Date(y, m - 1, 1).getDay() + 6) % 7;
    const total = calDays(y, m);
    const cells = Math.ceil((offset + total) / 7) * 7;
    for (let i = 0; i < cells; i++) {
      const day = i - offset + 1;
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'mc-cell';
      if (day < 1 || day > total) {
        b.className += ' blank';
        b.disabled = true;
        grid.appendChild(b);
        continue;
      }
      const ds = y + '-' + calPad(m) + '-' + calPad(day);
      b.textContent = String(day);
      b.dataset.date = ds;
      if (ds === today) b.className += ' today';
      if (ds === calState.sel) b.className += ' sel';
      const items = marks[ds] || [];
      if (items.length) {
        b.className += ' has-rem';
        b.title = items.map((it) => it.label).join('\n');
        const dot = document.createElement('span');
        dot.className = 'mc-dot ' + items[0].cls;
        b.appendChild(dot);
      }
      grid.appendChild(b);
    }
    const sel = calState.sel || today;
    const picked = marks[sel] || [];
    const selLabel = sel.slice(0, 4) + '年' + Number(sel.slice(5, 7)) + '月' + Number(sel.slice(8, 10)) + '日';
    if (picked.length) {
      detail.textContent = selLabel + '：' + picked.map((it) => it.label).join('；');
    } else if (sel === today) {
      detail.textContent = '今天 ' + selLabel + ' 没有日程提醒；红点标记有提醒的日子。';
    } else if (today.slice(0, 7) !== y + '-' + calPad(m)) {
      detail.textContent = '红点标记有提醒的日子，点日期看详情。';
    } else {
      detail.textContent = selLabel + ' 没有日程提醒；红点标记有提醒的日子。';
    }
  }

  function fillCareInputs(tasks) {
    const byId = {};
    (tasks || []).forEach((t) => { byId[t.id] = t; });
    const sed = byId.care_sedentary;
    const off = byId.care_offwork;
    if (sed) {
      $('rem-sed-enabled').checked = !!sed.enabled;
      $('rem-sed-min').value = sed.minutes;
      $('rem-sed-start').value = sed.start || '';
      $('rem-sed-end').value = sed.end || '';
    }
    if (off) {
      $('rem-off-enabled').checked = !!off.enabled;
      $('rem-off-time').value = off.time || '';
    }
  }

  function renderReminders() {
    const tasks = (remData && remData.tasks) || [];
    const byId = {};
    let en = 0;
    tasks.forEach((t) => { byId[t.id] = t; if (t.enabled) en += 1; });
    $('rem-note').textContent = remData ? ('开启 ' + en + ' / 共 ' + tasks.length + ' 个') : '未加载';
    const sed = byId.care_sedentary;
    if (sed) $('rem-sed-state').textContent = sed.enabled ? ('下次 ' + remClock(sed.next_at)) : '已关闭';
    const off = byId.care_offwork;
    let offDismissed = false;
    if (off) {
      const today = (remData && remData.today) || '';
      if (!off.enabled) $('rem-off-state').textContent = '已关闭';
      else if (off.dismiss_date === today) { $('rem-off-state').textContent = '今晚已放过'; offDismissed = true; }
      else if (off.last_date === today) $('rem-off-state').textContent = '今晚已催过';
      else $('rem-off-state').textContent = '每天 ' + (off.time || '');
    }
    $('rem-off-dismiss').disabled = !off || !off.enabled || offDismissed;
    renderCalendar();

    const list = $('rem-list');
    list.textContent = '';
    $('rem-count').textContent = tasks.length + ' 个';
    if (!tasks.length) {
      const empty = document.createElement('div');
      empty.className = 'led-empty';
      empty.textContent = service.online ? '还没有提醒。' : '本地服务未启动，启动后在这里管理提醒。';
      list.appendChild(empty);
      return;
    }
    tasks.forEach((t) => {
      const row = document.createElement('div');
      row.className = 'led-row rem-row';
      const main = document.createElement('div');
      main.className = 'led-main';
      const title = document.createElement('b');
      title.className = 'led-item';
      title.textContent = t.title || '提醒';
      const kind = document.createElement('span');
      kind.className = 'tag';
      kind.textContent = REM_KIND_LABEL[t.kind] || t.kind;
      const desc = document.createElement('span');
      desc.className = 'led-date';
      desc.textContent = remTaskDesc(t);
      main.appendChild(title);
      main.appendChild(kind);
      main.appendChild(desc);
      if (t.builtin) {
        const bi = document.createElement('span');
        bi.className = 'tag cloud';
        bi.textContent = '内置';
        main.appendChild(bi);
      }
      if (t.source_memory_id) {
        const sm = document.createElement('span');
        sm.className = 'tag cloud';
        sm.textContent = '记忆同步';
        main.appendChild(sm);
      }
      const right = document.createElement('div');
      right.className = 'rem-acts';
      const mk = (cls, text, act, extra) => {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = cls;
        b.textContent = text;
        b.dataset.remAct = act;
        b.dataset.id = t.id;
        if (extra) b.dataset.next = extra;
        return b;
      };
      const doneOnce = t.kind === 'once' && t.fired;
      if (!doneOnce) {
        right.appendChild(mk('led-del rem-toggle' + (t.enabled ? ' on' : ''), t.enabled ? '关闭' : '开启', 'toggle', t.enabled ? '0' : '1'));
        right.appendChild(mk('led-del', '试播', 'fire'));
      }
      if (!t.builtin && !t.source_memory_id) right.appendChild(mk('led-del', '删除', 'delete'));
      row.appendChild(main);
      row.appendChild(right);
      list.appendChild(row);
    });
  }

  async function loadReminders(force) {
    if (!service.online) { renderReminders(); return; }
    if (remBusy) return;
    remBusy = true;
    try {
      const r = await fetch('reminders', { cache: 'no-store' });
      const j = await r.json();
      if (!r.ok || !j.ok) throw new Error((j && j.err) || ('HTTP ' + r.status));
      remData = j;
      if (force || (!setTabState.remDirty && !setTabState.remLoaded)) {
        fillCareInputs(j.tasks);
        setTabState.remLoaded = true;
        setTabState.remDirty = false;
      }
    } catch (e) {
      // keep last data
    }
    remBusy = false;
    renderReminders();
  }

  function applyRemTasks(tasks) {
    remData = Object.assign({}, remData || {}, { tasks: tasks || [] });
    renderReminders();
  }

  async function postReminder(path, obj, msgId, okText, after) {
    if (!service.online) { setMsg(msgId, '本地服务未启动', false); return; }
    try {
      const out = await postJson(path, obj);
      if (!out.r.ok || !out.j || !out.j.ok) throw new Error((out.j && out.j.err) || ('HTTP ' + out.r.status));
      if (out.j.tasks) applyRemTasks(out.j.tasks);
      if (after) after(out.j);
      if (okText) setMsg(msgId, okText, true);
      return out.j;
    } catch (err) {
      setMsg(msgId, '操作失败：' + ((err && err.message) || '未知错误'), false);
      return null;
    }
  }

  async function saveCare(which) {
    const isSed = which === 'sed';
    const msgId = isSed ? 'rem-sed-msg' : 'rem-off-msg';
    if (!service.online) { setMsg(msgId, '本地服务未启动', false); return; }
    const id = isSed ? 'care_sedentary' : 'care_offwork';
    const patch = { id: id };
    if (isSed) {
      const mins = Number($('rem-sed-min').value);
      const start = $('rem-sed-start').value;
      const end = $('rem-sed-end').value;
      if (!(mins >= 1) || mins !== Math.floor(mins)) { setMsg(msgId, '间隔分钟要填正整数', false); return; }
      if (Boolean(start) !== Boolean(end)) { setMsg(msgId, '活跃起止时间要同时填写或同时留空', false); return; }
      patch.enabled = $('rem-sed-enabled').checked;
      patch.minutes = mins;
      patch.start = start;
      patch.end = end;
    } else {
      const tm = $('rem-off-time').value;
      if ($('rem-off-enabled').checked && !tm) { setMsg(msgId, '先选下班时间', false); return; }
      patch.enabled = $('rem-off-enabled').checked;
      if (tm) patch.time = tm;
    }
    setTabState.remDirty = false;
    await postReminder('reminders/update', patch, msgId,
      isSed ? '久坐送奶茶设置已保存' : '下班拦截设置已保存',
      (j) => { if (j.tasks) { fillCareInputs(j.tasks); setTabState.remLoaded = true; } });
  }

  async function fireReminder(id, msgId) {
    if (!service.online) { setMsg(msgId, '本地服务未启动', false); return; }
    if (!service.status || !service.status.online) { setMsg(msgId, '板子不在线，播报送不到', false); return; }
    try {
      const out = await postJson('reminders/fire', { id: id });
      if (!out.r.ok || !out.j || !out.j.ok) throw new Error((out.j && out.j.err) || ('HTTP ' + out.r.status));
      const j = out.j;
      if (j.delivered) {
        setMsg(msgId, '已推到板子，马上播报：「' + (j.reply || '') + '」', true);
      } else {
        if (j.audios && j.audios.length) playAudios(j.audios);
        setMsg(msgId, (j.sleeping ? '板子在睡觉，没打扰它；先在本机试听' : '板子没收到，先在本机试听') +
          '：「' + (j.reply || '') + '」', false);
      }
    } catch (err) {
      setMsg(msgId, '试播失败：' + ((err && err.message) || '未知错误'), false);
    }
  }

  function dismissReminder(id, msgId) {
    return postReminder('reminders/dismiss', { id: id }, msgId, '好，今晚先不催了，明天照常。');
  }

  function toggleReminder(id, nextEnabled) {
    return postReminder('reminders/update', { id: id, enabled: nextEnabled },
      'rem-msg', '已' + (nextEnabled ? '开启' : '关闭') + '这条提醒');
  }

  function deleteReminder(id) {
    return postReminder('reminders/delete', { id: id }, 'rem-msg', '已删除提醒');
  }

  function syncRemKind() {
    const k = $('rem-kind').value;
    const isAnnual = k === 'annual';
    $('rem-annual-wrap').classList.toggle('hidden', !isAnnual);
    $('rem-message-wrap').classList.toggle('hidden', k === 'pomodoro');
    $('rem-num-wrap').classList.toggle('hidden', k === 'daily' || isAnnual);
    $('rem-time-wrap').classList.toggle('hidden', k !== 'daily' && !isAnnual);
    $('rem-start-wrap').classList.toggle('hidden', k !== 'interval');
    $('rem-end-wrap').classList.toggle('hidden', k !== 'interval');
    $('rem-rest-wrap').classList.toggle('hidden', k !== 'pomodoro');
    if (isAnnual && !$('rem-time').value) $('rem-time').value = '09:00';
    const num = $('rem-num');
    const defs = { once: '10', interval: '60', pomodoro: '25' };
    const labels = { once: '几分钟后', interval: '间隔分钟', pomodoro: '专注分钟' };
    if (k !== 'daily' && !isAnnual) $('rem-num-label').textContent = labels[k];
    if (k !== 'daily' && !isAnnual && num.dataset.kind !== k) {
      num.dataset.kind = k;
      num.value = defs[k];
      num.max = k === 'once' ? '10080' : (k === 'pomodoro' ? '180' : '1440');
    }
  }

  async function addReminder() {
    if (!service.online) { setMsg('rem-add-msg', '本地服务未启动', false); return; }
    const kind = $('rem-kind').value;
    const title = $('rem-title').value.trim();
    const message = $('rem-message').value.trim();
    const occasion = $('rem-occasion').value;
    const annualTitles = { birthday: '生日提醒', anniversary: '纪念日提醒', custom: '每年提醒' };
    const defTitle = kind === 'pomodoro' ? '番茄钟' : (kind === 'annual' ? (annualTitles[occasion] || '每年提醒') : '提醒');
    const obj = { kind: kind, title: title || defTitle };
    if (kind !== 'pomodoro') obj.message = message;
    if (kind === 'once') {
      const m = Number($('rem-num').value);
      if (!(m > 0)) { setMsg('rem-add-msg', '倒计时要填大于 0 的分钟数', false); return; }
      obj.in_minutes = m;
    } else if (kind === 'daily') {
      const tm = $('rem-time').value;
      if (!tm) { setMsg('rem-add-msg', '每天提醒要先选时间', false); return; }
      obj.time = tm;
    } else if (kind === 'interval') {
      const m = Number($('rem-num').value);
      if (!(m > 0)) { setMsg('rem-add-msg', '间隔分钟要大于 0', false); return; }
      const s = $('rem-start').value;
      const e = $('rem-end').value;
      if (Boolean(s) !== Boolean(e)) { setMsg('rem-add-msg', '活跃起止时间要同时填写或同时留空', false); return; }
      obj.minutes = m;
      if (s) { obj.start = s; obj.end = e; }
    } else if (kind === 'pomodoro') {
      const m = Number($('rem-num').value);
      const r = Number($('rem-rest').value || 5);
      if (!(m > 0)) { setMsg('rem-add-msg', '专注分钟要大于 0', false); return; }
      obj.minutes = m;
      obj.rest = r > 0 ? r : 5;
    } else if (kind === 'annual') {
      const mo = Number($('rem-month').value);
      const dy = Number($('rem-day').value);
      const lunar = $('rem-lunar').checked;
      if (!(mo >= 1 && mo <= 12) || mo !== Math.floor(mo)) { setMsg('rem-add-msg', '月份要填 1~12', false); return; }
      const maxD = lunar ? 30 : new Date(2024, mo, 0).getDate();
      if (!(dy >= 1 && dy <= maxD) || dy !== Math.floor(dy)) {
        setMsg('rem-add-msg', '日期要填 1~' + maxD + (lunar ? '（农历）' : ''), false);
        return;
      }
      obj.month = mo;
      obj.day = dy;
      obj.lunar = lunar;
      obj.occasion = occasion;
      obj.time = $('rem-time').value || '09:00';
    }
    const j = await postReminder('reminders/add', obj, 'rem-add-msg', null);
    if (!j) return;
    $('rem-title').value = '';
    $('rem-message').value = '';
    setMsg('rem-add-msg', '添加成功：' + ((j.task && j.task.title) || title || '提醒'), true);
  }

  // ---------------- 长期记忆 D1 ----------------
  function renderMemory() {
    const items = (memData && memData.items) || [];
    $('mem-note').textContent = memData ? (items.length + ' 条') : '未加载';
    const list = $('mem-list');
    list.textContent = '';
    if (!items.length) {
      const empty = document.createElement('div');
      empty.className = 'led-empty';
      empty.textContent = service.online
        ? '还没记住任何事。对小千千说「记住我喜欢喝奶茶」，或在上面添加一条。'
        : '本地服务未启动，启动后在这里管理长期记忆。';
      list.appendChild(empty);
      return;
    }
    items.forEach((m) => {
      const row = document.createElement('div');
      row.className = 'led-row mem-row';
      const main = document.createElement('div');
      main.className = 'led-main';
      const kind = document.createElement('span');
      kind.className = 'tag cloud';
      kind.textContent = MEM_KIND_LABEL[m.kind] || m.kind;
      const text = document.createElement('b');
      text.className = 'mem-text';
      text.textContent = m.text;
      main.appendChild(kind);
      main.appendChild(text);
      if (m.source === 'chat') {
        const src = document.createElement('span');
        src.className = 'tag';
        src.textContent = '聊天自动记';
        main.appendChild(src);
      }
      const right = document.createElement('div');
      right.className = 'rem-acts';
      const del = document.createElement('button');
      del.type = 'button';
      del.className = 'led-del';
      del.textContent = '忘掉';
      del.dataset.memDel = String(m.id);
      right.appendChild(del);
      row.appendChild(main);
      row.appendChild(right);
      list.appendChild(row);
    });
  }

  async function loadMemory() {
    if (!service.online) { renderMemory(); return; }
    if (memBusy) return;
    memBusy = true;
    try {
      const r = await fetch('memory', { cache: 'no-store' });
      const j = await r.json();
      if (!r.ok || !j.ok) throw new Error((j && j.err) || ('HTTP ' + r.status));
      memData = j;
    } catch (e) {}
    memBusy = false;
    renderMemory();
  }

  function applyMemItems(j) {
    if (j && Array.isArray(j.items)) memData = { ok: 1, items: j.items, count: j.items.length };
    renderMemory();
  }

  async function postMemory(path, obj, msgId, okText, after) {
    if (!service.online) { setMsg(msgId, '本地服务未启动', false); return null; }
    try {
      const out = await postJson(path, obj);
      if (!out.r.ok || !out.j || !out.j.ok) throw new Error((out.j && out.j.err) || ('HTTP ' + out.r.status));
      applyMemItems(out.j);
      if (after) after(out.j);
      if (okText) setMsg(msgId, okText, true);
      return out.j;
    } catch (err) {
      setMsg(msgId, '操作失败：' + ((err && err.message) || '未知错误'), false);
      return null;
    }
  }

  async function addMemory() {
    const text = $('mem-text').value.trim();
    if (!text) { setMsg('mem-add-msg', '先填要记住的内容', false); return; }
    const j = await postMemory('memory/add', { kind: $('mem-kind').value, text: text }, 'mem-add-msg', null);
    if (!j) return;
    $('mem-text').value = '';
    setMsg('mem-add-msg', j.dup ? '这条已经记过了' : ('已记住：' + ((j.item && j.item.text) || text)), true);
  }

  function deleteMemory(id) {
    return postMemory('memory/delete', { id: Number(id) }, 'mem-msg', '已忘掉这条记忆');
  }

  async function applyVol(target) {
    if (!service.online) { setMsg('set-vol-msg', '本地服务未启动', false); return; }
    const st = service.status || {};
    if (!st.online) { setMsg('set-vol-msg', '板子不在线，等它连上再调', false); return; }
    const cur = volPct(st.vol);
    const want = Number(target);
    if (isNaN(want)) { setMsg('set-vol-msg', '音量数字不对', false); return; }
    const nv = Math.max(0, Math.min(100, Math.floor(want / 5) * 5));
    if (nv === cur) {
      setMsg('set-vol-msg', nv === 0 ? '已经是静音了' : (nv === 100 ? '已经是最大声了' : '现在就是 ' + volLabel(nv)), true);
      return;
    }
    try {
      const j = await postServiceJson('volume', { vol: nv });
      const ok = !!(j && j.ok && j.delivered);
      setMsg('set-vol-msg', ok ? ('已把音量设为 ' + volLabel(nv) + '，约 0.5 秒后板子回报') : ('音量指令没送到板子（目标 ' + volLabel(nv) + '）'), ok);
      refreshStatus();
    } catch (err) {
      setMsg('set-vol-msg', '发送失败：' + ((err && err.message) || '网络不通'), false);
    }
  }

  function fallbackCopy(text) {
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand('copy');
      document.body.removeChild(ta);
      return ok;
    } catch (e) { return false; }
  }

  function copyLanUrl() {
    const url = $('st-lan').textContent.trim();
    if (!url || url === '—') { setMsg('st-copy-msg', '地址还没拿到，等状态刷新', false); return; }
    const done = () => setMsg('st-copy-msg', '已复制：' + url, true);
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(url).then(done).catch(() => {
        if (fallbackCopy(url)) done(); else setMsg('st-copy-msg', '浏览器不支持自动复制，请手动选中上面的地址', false);
      });
    } else if (fallbackCopy(url)) {
      done();
    } else {
      setMsg('st-copy-msg', '浏览器不支持自动复制，请手动选中上面的地址', false);
    }
  }

  // ---------------- tabs & cloud settings ----------------
  const TAB_NAMES = ['chat', 'control', 'status', 'ledger', 'settings', 'debug'];

  function setTab(name, silent) {
    const tab = TAB_NAMES.indexOf(name) >= 0 ? name : 'chat';
    store.set(LS.tab, tab);
    document.querySelectorAll('#tabs .tab').forEach((b) => {
      b.classList.toggle('on', b.dataset.tab === tab);
    });
    TAB_NAMES.forEach((t) => {
      const el = $('view-' + t);
      if (el) el.classList.toggle('hidden', t !== tab);
    });
    if (!silent && tab === 'chat' && service.online) {
      pollBoardHistory();
      scrollBottom();
    }
    if (!silent && tab === 'ledger') refreshLedger(true);
    if (!silent && tab === 'settings') { loadModelProfiles(false); loadSettingsTab(false); loadReminders(false); loadMemory(); }
    if (!silent && tab === 'status') refreshLedger(true);
    if (!silent && tab === 'debug') updateDebugStatus();
  }

  function maskKey(k) {
    if (!k) return '';
    if (k.length <= 10) return '••••';
    return k.slice(0, 4) + '••••' + k.slice(-4);
  }

  function openCloudModal() {
    const keyInput = $('cloud-key');
    keyInput.value = '';
    keyInput.placeholder = cloud.key
      ? ('已保存 ' + maskKey(cloud.key) + '（输入新 Key 可替换）')
      : 'sk-……（只保存在本浏览器 localStorage）';
    $('cloud-model').value = cloud.model || 'qwen-plus-character';
    $('cloud-voice').checked = !!cloud.voice;
    if ($('set-read-voice')) $('set-read-voice').checked = !!cloud.voice;
    $('cloud-modal').classList.remove('hidden');
    setTimeout(() => { try { keyInput.focus(); } catch (e) {} }, 60);
  }

  function closeCloudModal() {
    $('cloud-modal').classList.add('hidden');
  }

  function saveCloud() {
    const k = $('cloud-key').value.trim();
    if (k) {
      cloud.key = k;
      store.set(LS.key, k);
    }
    cloud.model = $('cloud-model').value.trim() || 'qwen-plus-character';
    cloud.voice = $('cloud-voice').checked;
    store.set(LS.model, cloud.model);
    store.set(LS.voice, cloud.voice ? '1' : '0');
    if ($('set-read-voice')) $('set-read-voice').checked = !!cloud.voice;
    closeCloudModal();
    applyRouteUI();
    updateStage();
    addSys(cloud.key ? '云直连设置已保存，没启动本地服务时也能聊了。' : '还没有填写 API Key，云直连暂时用不了。');
  }

  function clearCloud() {
    cloud.key = '';
    store.del(LS.key);
    $('cloud-key').value = '';
    $('cloud-key').placeholder = 'sk-……（只保存在本浏览器 localStorage）';
    applyRouteUI();
    updateStage();
    addSys('已清除本机浏览器里保存的 API Key。');
  }

  // ---------------- reset ----------------
  async function resetFlow() {
    if (!window.confirm('清空网页和板子共用的对话记忆？')) return;
    stopAudio();
    if (service.online) {
      try { await fetch('reset', { method: 'POST' }); } catch (e) {}
    }
    store.del(LS.hist);
    ownTurns = [];
    seenBoard = [];
    chatEl.textContent = '';
    addSys('对话记忆已清空');
    addMsg('bot', GREETING);
  }

  // ---------------- bindings & init ----------------
  function bindStatic() {
    document.querySelectorAll('#tabs .tab').forEach((b) => {
      b.addEventListener('click', () => setTab(b.dataset.tab));
    });

    document.querySelectorAll('#route-seg .seg-btn').forEach((b) => {
      b.addEventListener('click', () => {
        routePref = b.dataset.route;
        store.set(LS.route, routePref);
        applyRouteUI();
        updateStage();
      });
    });

    formEl.addEventListener('submit', (e) => {
      e.preventDefault();
      const text = inputEl.value.trim();
      if (!text) return;
      inputEl.value = '';
      sendText(text);
    });
    inputEl.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && (e.isComposing || e.keyCode === 229)) e.preventDefault();
    });

    const boardForm = $('board-form');
    const boardInput = $('board-input');
    boardForm.addEventListener('submit', (e) => {
      e.preventDefault();
      const text = boardInput.value.trim();
      if (!text) return;
      boardInput.value = '';
      sendBoard(text);
      boardInput.focus();
    });

    document.querySelectorAll('.cmd-btn[data-say]').forEach((b) => {
      b.addEventListener('click', () => sendBoard(b.dataset.say));
    });

    document.querySelectorAll('#dbg-mode [data-dbg-mode]').forEach((b) => {
      b.addEventListener('click', () => setDebugMode(b.dataset.dbgMode));
    });
    $('dbg-form').addEventListener('submit', (e) => {
      e.preventDefault();
      const inp = $('dbg-input');
      const text = inp.value.trim();
      if (!text) { inp.focus(); return; }
      inp.value = '';
      sendDebug(text);
      inp.focus();
    });
    $('dbg-input').addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && (e.isComposing || e.keyCode === 229)) e.preventDefault();
    });
    $('dbg-catalog').addEventListener('click', (e) => {
      const b = e.target.closest ? e.target.closest('[data-dbg-say]') : null;
      if (!b) return;
      if (b.dataset.confirm && !window.confirm(b.dataset.confirm)) return;
      sendDebug(b.dataset.dbgSay);
    });
    $('dbg-log').addEventListener('click', async (e) => {
      const retry = e.target.closest ? e.target.closest('[data-dbg-retry]') : null;
      if (retry) {
        sendDebug(retry.dataset.dbgRetry, retry.dataset.dbgMode);
        return;
      }
      const copy = e.target.closest ? e.target.closest('[data-dbg-copy]') : null;
      if (!copy) return;
      const item = copy.closest('.dbg-item');
      if (!item || !item.__copyText) return;
      const ok = await copyText(item.__copyText);
      copy.textContent = ok ? '已复制' : '复制失败';
      setTimeout(() => { copy.textContent = '复制 JSON'; }, 1200);
    });
    $('dbg-clear').addEventListener('click', clearDebugLog);

    $('btn-reset').addEventListener('click', resetFlow);
    $('btn-cloud').addEventListener('click', openCloudModal);
    $('cloud-close').addEventListener('click', closeCloudModal);
    $('cloud-save').addEventListener('click', saveCloud);
    $('cloud-clear').addEventListener('click', clearCloud);
    $('cloud-modal').addEventListener('click', (e) => {
      if (e.target === $('cloud-modal')) closeCloudModal();
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') closeCloudModal();
    });

    $('ledger-form').addEventListener('submit', (e) => {
      e.preventDefault();
      const item = $('lg-item').value.trim();
      const amountRaw = $('lg-amount').value.trim();
      const amount = Number(amountRaw);
      if (!item) { setMsg('lg-msg', '先填花销项目，例如：奶茶', false); $('lg-item').focus(); return; }
      if (!amountRaw || !(amount > 0)) { setMsg('lg-msg', '金额要大于 0 哦', false); $('lg-amount').focus(); return; }
      addLedger(item, amount).then(() => {
        if (!/失败/.test($('lg-msg').textContent)) {
          $('lg-item').value = '';
          $('lg-amount').value = '';
          $('lg-item').focus();
        }
      });
    });
    $('ledger-refresh').addEventListener('click', () => refreshLedger(true));
    $('lg-list').addEventListener('click', (e) => {
      const btn = e.target.closest ? e.target.closest('.led-del') : null;
      if (!btn) return;
      if (!window.confirm('删除这笔记录？')) return;
      deleteLedger(btn.dataset.ts);
    });

    document.querySelectorAll('#mp-providers .mp-prov').forEach((b) => {
      b.addEventListener('click', () => chooseProvider(b.dataset.provider));
    });
    $('mp-provider').addEventListener('change', () => chooseProvider($('mp-provider').value));
    $('mp-new').addEventListener('click', newProfile);
    $('mp-add-model').addEventListener('click', () => { flushPendingModel(); setModelMsg('', null); });
    $('mp-new-model').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); flushPendingModel(); setModelMsg('', null); }
    });
    $('mp-test').addEventListener('click', testModelProfile);
    $('mp-save').addEventListener('click', saveModelProfile);
    $('mp-delete').addEventListener('click', () => {
      if (modelState.editingId) deleteModelProfile(modelState.editingId);
    });
    $('vk-save').addEventListener('click', saveVoiceKey);
    bindEye('mp-key-eye', 'mp-key');
    bindEye('vk-eye', 'vk-key');
    if ($('set-read-voice')) {
      $('set-read-voice').checked = !!cloud.voice;
      $('set-read-voice').addEventListener('change', () => {
        cloud.voice = $('set-read-voice').checked;
        store.set(LS.voice, cloud.voice ? '1' : '0');
        if ($('cloud-voice')) $('cloud-voice').checked = cloud.voice;
      });
    }
    $('chat-guide-btn').addEventListener('click', () => {
      setTab('settings');
      const el = $('set-models');
      if (el && el.scrollIntoView) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });

    $('set-city-form').addEventListener('submit', (e) => { e.preventDefault(); saveCity(); });
    $('set-voice-form').addEventListener('submit', (e) => { e.preventDefault(); saveVoice(); });
    if ($('set-music-form')) $('set-music-form').addEventListener('submit', (e) => { e.preventDefault(); saveMusicDir(); });
    if ($('set-auto-chat-form')) $('set-auto-chat-form').addEventListener('submit', (e) => { e.preventDefault(); saveAutoChat(); });
    $('set-persona-save').addEventListener('click', () => savePersona(false));
    $('set-persona-reset').addEventListener('click', () => {
      if (window.confirm('恢复成默认的傲娇大小姐人设？当前修改会被覆盖。')) savePersona(true);
    });
    $('set-persona').addEventListener('input', () => { setTabState.personaDirty = true; });
    document.querySelectorAll('[data-vol-step]').forEach((b) => {
      b.addEventListener('click', () => {
        const cur = volPct((service.status || {}).vol);
        applyVol(cur + Number(b.dataset.volStep));
      });
    });
    document.querySelectorAll('[data-vol-set]').forEach((b) => {
      b.addEventListener('click', () => applyVol(Number(b.dataset.volSet)));
    });
    $('rem-kind').addEventListener('change', syncRemKind);
    syncRemKind();
    ['rem-sed-enabled', 'rem-sed-min', 'rem-sed-start', 'rem-sed-end',
     'rem-off-enabled', 'rem-off-time'].forEach((id) => {
      $(id).addEventListener('input', () => { setTabState.remDirty = true; });
      $(id).addEventListener('change', () => { setTabState.remDirty = true; });
    });
    $('rem-sed-save').addEventListener('click', () => saveCare('sed'));
    $('rem-off-save').addEventListener('click', () => saveCare('off'));
    $('rem-sed-fire').addEventListener('click', () => fireReminder('care_sedentary', 'rem-sed-msg'));
    $('rem-off-fire').addEventListener('click', () => fireReminder('care_offwork', 'rem-off-msg'));
    $('rem-off-dismiss').addEventListener('click', () => dismissReminder('care_offwork', 'rem-off-msg'));
    $('rem-add-form').addEventListener('submit', (e) => { e.preventDefault(); addReminder(); });
    $('mini-cal').addEventListener('click', (e) => {
      const nav = e.target.closest ? e.target.closest('[data-cal-nav]') : null;
      if (nav) {
        const step = Number(nav.dataset.calNav);
        if (step === 0) {
          const today = (remData && remData.today) || '';
          const n = new Date();
          calState.y = today ? Number(today.slice(0, 4)) : n.getFullYear();
          calState.m = today ? Number(today.slice(5, 7)) : n.getMonth() + 1;
          calState.sel = '';
        } else {
          const baseY = calState.y || new Date().getFullYear();
          const baseM = calState.m || (new Date().getMonth() + 1);
          const d = new Date(baseY, baseM - 1 + step, 1);
          calState.y = d.getFullYear();
          calState.m = d.getMonth() + 1;
          calState.sel = '';
        }
        renderCalendar();
        return;
      }
      const cell = e.target.closest ? e.target.closest('[data-date]') : null;
      if (!cell) return;
      calState.sel = cell.dataset.date;
      renderCalendar();
    });
    $('rem-list').addEventListener('click', (e) => {
      const btn = e.target.closest ? e.target.closest('[data-rem-act]') : null;
      if (!btn) return;
      const act = btn.dataset.remAct;
      const id = btn.dataset.id;
      if (act === 'fire') fireReminder(id, 'rem-msg');
      else if (act === 'toggle') toggleReminder(id, btn.dataset.next === '1');
      else if (act === 'delete') {
        if (!window.confirm('删除这条提醒？')) return;
        deleteReminder(id);
      }
    });
    $('mem-add-form').addEventListener('submit', (e) => { e.preventDefault(); addMemory(); });
    $('mem-list').addEventListener('click', (e) => {
      const btn = e.target.closest ? e.target.closest('[data-mem-del]') : null;
      if (!btn) return;
      if (!window.confirm('让本小姐忘掉这条记忆？')) return;
      deleteMemory(btn.dataset.memDel);
    });
    $('st-copy').addEventListener('click', copyLanUrl);
    $('st-cloud-open').addEventListener('click', openCloudModal);
    $('set-cloud-open').addEventListener('click', openCloudModal);

    const chips = $('chips');
    CHIPS.forEach((c) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'chip';
      b.textContent = c;
      b.addEventListener('click', () => sendText(c));
      chips.appendChild(b);
    });
  }

  async function init() {
    bindStatic();
    const savedTab = store.get(LS.tab);
    setTab(TAB_NAMES.indexOf(savedTab) >= 0 ? savedTab : 'chat', true);
    applyRouteUI();
    updateStage();
    await refreshStatus();
    booting = false;
    if (service.online) {
      await loadHistory();
      refreshLedger(true);
    } else {
      renderLocalHistory();
      renderLedger();
    }
    setInterval(refreshStatus, 1500);
    setInterval(() => {
      if (service.online && !document.hidden) pollBoardHistory();
    }, 3000);
    setInterval(() => {
      if (!service.online || document.hidden) return;
      const tab = store.get(LS.tab);
      if (tab === 'ledger' || tab === 'status') refreshLedger();
      if (tab === 'settings') { loadReminders(false); loadMemory(); }
    }, 4000);
  }

  init();
})();
