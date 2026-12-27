# -*- coding: utf-8 -*-
"""Multi-user portal for 小千千.

One HTTP server on the LAN (default :8000) that:
  * serves register / login / account pages (API keys + device pairing tokens)
  * reverse-proxies /u/<username>/... to that user's own brain.py worker
    (127.0.0.1:8100+uid, separate data dir + separate API keys)
  * routes board requests (/hello /cmd /voice /voice/stream /text /audio/...)
    to the user that owns the ?token=, falling back to the owner account for
    boards that have not been paired yet (old firmware without TOKEN).
"""
import atexit
import html
import http.client
import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

import accounts
import model_profiles
from netutil import broadcast_targets, local_ip

SERVER_DIR = Path(__file__).resolve().parent
PORT = int(os.environ.get("PORTAL_PORT", "8000"))
HOST = os.environ.get("PORTAL_HOST", "0.0.0.0").strip() or "0.0.0.0"
UDP_PORT = int(os.environ.get("BRAIN_UDP_PORT", "8002"))
WORKER_BASE_PORT = int(os.environ.get("PORTAL_WORKER_PORT_BASE", "8100"))
COOKIE_NAME = "qqsid"

BOARD_GET = ("/hello", "/cmd")
BOARD_POST = ("/voice", "/voice/stream", "/text")


class WorkerError(Exception):
    pass


def _port_busy(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.25)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


class WorkerManager:
    """One brain.py child process per user, bound to 127.0.0.1 on its own port."""

    def __init__(self, base_port=WORKER_BASE_PORT, server_dir=SERVER_DIR):
        self.base_port = base_port
        self.server_dir = Path(server_dir)
        self.python = os.environ.get("PORTAL_WORKER_PYTHON") or sys.executable
        self.start_timeout = float(os.environ.get("PORTAL_WORKER_TIMEOUT", "30"))
        self._lock = threading.Lock()
        self._ulocks = {}
        self._procs = {}                    # user id -> {"proc": Popen, "port": int}
        atexit.register(self.shutdown_all)

    def _ulock(self, uid):
        with self._lock:
            lk = self._ulocks.get(uid)
            if lk is None:
                lk = threading.RLock()
                self._ulocks[uid] = lk
            return lk

    def _choose_port(self, uid):
        pref = self.base_port + (int(uid) - 1)
        for p in range(pref, pref + 200):
            if not _port_busy(p):
                return p
        raise WorkerError("没有可用的工作端口")

    def _worker_env(self, user, port):
        env = dict(os.environ)
        for k in ("DASHSCOPE_API_KEY", "AMAP_KEY", "QWEN_URL", "QWEN_MODEL",
                  "TTS_MODEL", "TTS_VOICE", "TTS_RATE", "ASR_MODE", "ASR_HEDGE_MS",
                  "QIANQIAN_DATA_DIR", "BRAIN_PORT", "BRAIN_HOST",
                  "QIANQIAN_NO_ENVFILE", "BRAIN_NO_BEACON", "QIANQIAN_NO_WARM"):
            env.pop(k, None)
        keys = accounts.keys_for(user["id"])
        for k in accounts.KEY_FIELDS:
            v = str(keys.get(k) or "").strip()
            if v:
                env[k] = v
        for k in accounts.SECRET_FIELDS:
            env.setdefault(k, "")
        env.update({
            "QIANQIAN_NO_ENVFILE": "1",
            "QIANQIAN_DATA_DIR": user["data_dir"],
            "BRAIN_HOST": "127.0.0.1",
            "BRAIN_PORT": str(port),
            "BRAIN_NO_BEACON": "1",
            "ASR_HEDGE_MS": "0",
            "PYTHONIOENCODING": "utf-8",
        })
        if os.environ.get("QIANQIAN_NO_WARM") == "1":
            env["QIANQIAN_NO_WARM"] = "1"
        return env

    def _wait_ready(self, port, proc, timeout):
        deadline = time.time() + timeout
        last = ""
        while time.time() < deadline:
            if proc.poll() is not None:
                raise WorkerError("大脑进程提前退出（code %s）" % proc.returncode)
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1.0)
                try:
                    conn.request("GET", "/status")
                    r = conn.getresponse()
                    r.read()
                    if r.status == 200:
                        return
                finally:
                    conn.close()
            except Exception as e:
                last = repr(e)
            time.sleep(0.2)
        raise WorkerError("大脑启动超时（%s）" % last)

    @staticmethod
    def _kill(entry):
        if not entry:
            return
        proc = entry.get("proc")
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    try:
                        proc.wait(timeout=3)
                    except Exception:
                        pass
        except Exception:
            pass

    def ensure(self, user):
        uid = user["id"]
        with self._ulock(uid):
            entry = self._procs.get(uid)
            if entry:
                if entry["proc"].poll() is None:
                    try:
                        self._wait_ready(entry["port"], entry["proc"], 15)
                        return entry["port"]
                    except WorkerError:
                        self._kill(entry)
                        self._procs.pop(uid, None)
                else:
                    self._procs.pop(uid, None)
            port = self._choose_port(uid)
            log_dir = accounts.USERS_DIR / user["username"]
            log_dir.mkdir(parents=True, exist_ok=True)
            log_path = log_dir / "worker.log"
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
            try:
                logf = open(log_path, "ab")
                try:
                    proc = subprocess.Popen(
                        [self.python, "-u", "-X", "utf8", str(self.server_dir / "brain.py")],
                        cwd=str(self.server_dir),
                        env=self._worker_env(user, port),
                        stdin=subprocess.DEVNULL, stdout=logf, stderr=subprocess.STDOUT,
                        creationflags=creationflags)
                finally:
                    logf.close()
            except Exception as e:
                raise WorkerError("无法启动大脑进程：%s" % e)
            try:
                (log_dir / "worker.pid").write_text(str(proc.pid), encoding="utf-8")
            except OSError:
                pass
            entry = {"proc": proc, "port": port}
            self._procs[uid] = entry
            try:
                self._wait_ready(port, proc, self.start_timeout)
            except WorkerError:
                self._procs.pop(uid, None)
                self._kill(entry)
                raise
            return port

    def restart(self, user):
        uid = user["id"]
        with self._ulock(uid):
            entry = self._procs.pop(uid, None)
            if entry:
                self._kill(entry)
                time.sleep(0.2)
            return self.ensure(user)

    def terminate(self, user):
        uid = user["id"]
        with self._ulock(uid):
            entry = self._procs.pop(uid, None)
        if entry:
            self._kill(entry)

    def shutdown_all(self):
        with self._lock:
            entries = list(self._procs.values())
            self._procs.clear()
        for e in entries:
            self._kill(e)


WM = WorkerManager()


# ------------------------------------------------------------------ HTML
_CSS = """
*{box-sizing:border-box}
body{margin:0;min-height:100vh;color:#3a2a52;font-family:"PingFang SC","Microsoft YaHei",system-ui,-apple-system,"Segoe UI",sans-serif;
background:radial-gradient(900px 520px at 6% -8%,#ffd0e4 0%,transparent 62%),radial-gradient(900px 620px at 100% 0%,#e0d2ff 0%,transparent 58%),linear-gradient(160deg,#fff4f9 0%,#f2ebff 55%,#ffeef6 100%);
background-attachment:fixed;-webkit-font-smoothing:antialiased}
.wrap{max-width:980px;margin:0 auto;padding:28px 18px 48px}
.hero{display:flex;align-items:center;gap:14px;margin-bottom:18px}
.hero img{width:56px;height:56px;border-radius:18px;object-fit:cover;box-shadow:0 10px 24px rgba(110,70,160,.22)}
.hero h1{margin:0;font-size:24px;letter-spacing:.02em}
.hero p{margin:4px 0 0;color:#7a6a96;font-size:13px}
.card{background:rgba(255,255,255,.82);border:1px solid rgba(122,90,170,.16);border-radius:22px;box-shadow:0 18px 40px rgba(110,70,160,.14);padding:20px 22px;margin-bottom:16px}
.grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
@media(max-width:720px){.grid2{grid-template-columns:1fr}}
h2{margin:0 0 10px;font-size:17px}
h3{margin:0 0 6px;font-size:15px}
p{margin:6px 0;font-size:13.5px;line-height:1.65;color:#5b4a7d}
.muted{color:#8a7a9e;font-size:12.5px}
label{display:block;font-size:12.5px;font-weight:700;color:#5b4a7d;margin:12px 0 5px}
input[type=text],input[type=password]{width:100%;padding:10px 12px;border:1px solid rgba(122,90,170,.26);border-radius:12px;font-size:14px;background:rgba(255,255,255,.9);color:#3a2a52;font-family:inherit}
input:focus{outline:none;border-color:#8b7cf0;box-shadow:0 0 0 3px rgba(139,124,240,.18)}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:6px;border:0;cursor:pointer;text-decoration:none;background:linear-gradient(135deg,#7a6bf0,#ff6fae);color:#fff;font-weight:800;font-size:14px;padding:10px 18px;border-radius:999px;box-shadow:0 8px 18px rgba(122,107,240,.28);font-family:inherit}
.btn:hover{filter:brightness(1.05)}
.btn.small{padding:6px 12px;font-size:12.5px;box-shadow:none}
.btn.ghost{background:rgba(255,255,255,.85);color:#5b4ad0;border:1px solid rgba(122,90,170,.28);box-shadow:none}
.btn.danger{background:linear-gradient(135deg,#f08080,#e05555);box-shadow:none}
.row{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:12px}
.banner{border-radius:14px;padding:10px 14px;margin-bottom:14px;font-size:13.5px;line-height:1.6}
.banner.ok{background:#e7f7f0;color:#1d7a5c;border:1px solid #b9e6d4}
.banner.err{background:#fff1e0;color:#a2540a;border:1px solid #ffd9ac}
.topbar{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:14px}
.chip{display:inline-block;background:rgba(122,90,170,.12);color:#5b4a7d;border-radius:999px;padding:3px 10px;font-size:12px;font-weight:700}
.owner{background:#ffe6f1;color:#c23d7e}
.dev{border:1px dashed rgba(122,90,170,.3);border-radius:14px;padding:12px 14px;margin-top:10px;background:rgba(255,255,255,.6)}
.dev .tok{width:100%;margin-top:6px;font-family:ui-monospace,Consolas,monospace;font-size:12.5px;padding:8px 10px;border:1px solid rgba(122,90,170,.22);border-radius:10px;background:#faf7ff;color:#40306b}
.dev-head{display:flex;justify-content:space-between;gap:10px;align-items:center;flex-wrap:wrap}
code{background:rgba(122,90,170,.1);padding:1px 6px;border-radius:6px;font-size:12.5px;color:#40306b}
pre{background:#2f2547;color:#f4ecff;border-radius:14px;padding:12px 14px;font-size:12.5px;overflow-x:auto;line-height:1.6}
.foot{margin-top:18px;text-align:center;color:#8a7a9e;font-size:12px}
.testsite{display:flex;flex-wrap:wrap;align-items:center;gap:8px;background:#fff7e0;border:1px solid #f0d58a;color:#7a5a00;border-radius:12px;padding:8px 12px;margin-bottom:14px;font-size:12.5px;line-height:1.5}
.testsite .tag{background:#7a5a00;color:#fff;border-radius:6px;padding:1px 6px;font-size:11px;font-weight:800;letter-spacing:.05em}
.pwwrap{position:relative}
.pwwrap input{padding-right:44px}
.pwtoggle{position:absolute;right:6px;top:50%;transform:translateY(-50%);width:32px;height:32px;display:inline-flex;align-items:center;justify-content:center;border:0;background:transparent;cursor:pointer;color:#7a6a96;border-radius:8px;padding:0}
.pwtoggle:hover{background:rgba(122,90,170,.1);color:#5b4ad0}
.pwtoggle svg{width:18px;height:18px;display:block}
.pwtoggle .eye-closed{display:none}
.pwtoggle.off .eye-open{display:none}
.pwtoggle.off .eye-closed{display:block}
.authwrap{min-height:calc(100vh - 120px);display:flex;align-items:center;justify-content:center;padding:18px 0}
.authcard{width:100%;max-width:420px;padding:26px 24px 22px;margin:0}
.auth-brand{display:flex;align-items:center;gap:12px;margin-bottom:16px}
.auth-logo{width:46px;height:46px;border-radius:15px;display:flex;align-items:center;justify-content:center;font-size:20px;font-weight:900;color:#fff;background:linear-gradient(135deg,#7a6bf0,#ff6fae);box-shadow:0 10px 22px rgba(122,107,240,.28)}
.auth-brand h1{margin:0;font-size:22px;line-height:1.15}
.auth-brand p{margin:3px 0 0;font-size:12.5px;color:#8a7a9e}
.authcard label{margin-top:13px}
.authcard .btn.authbtn{width:100%;margin-top:18px;padding:12px 18px;font-size:15px}
.authswitch{margin:16px 0 0;text-align:center;font-size:13.5px}
.authswitch a{color:#5b4ad0;font-weight:800;text-decoration:none}
.authswitch a:hover{text-decoration:underline}
.authnote{margin:8px 0 0;text-align:center;font-size:12px;color:#9a8aae}
"""


def _test_badge():
    return ("<div class=\"testsite\"><span class=\"tag\">TEST</span>"
            "<span>测试型官网 · 本机 IP <code>%s:%d</code> 开放测试站；仅供这台电脑测试用，"
            "不是对外分发的正式官网。</span></div>"
            % (html.escape(local_ip()), PORT))


def _page(title, body):
    return ("<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<title>%s</title><style>%s</style></head><body><div class=\"wrap\">%s%s"
            "<div class=\"foot\">小千千 · 测试型官网（本机测试版；每个账号独立数据、独立工作流）</div>"
            "</div></body></html>" % (html.escape(title), _CSS, _test_badge(), body))


def _banner(msg="", err=""):
    out = ""
    if msg:
        out += "<div class=\"banner ok\">%s</div>" % html.escape(msg)
    if err:
        out += "<div class=\"banner err\">%s</div>" % html.escape(err)
    return out


def _hero(sub=""):
    return ("<div class=\"hero\"><div><h1>小千千 · 千问大小姐</h1><p>%s</p></div></div>"
            % html.escape(sub))


def _user_url(username):
    return "/u/%s/" % quote(username, safe="")


_SVG_EYE_OPEN = ('<svg class="eye-open" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
                 'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
                 '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/>'
                 '<circle cx="12" cy="12" r="3"/></svg>')
_SVG_EYE_CLOSED = ('<svg class="eye-closed" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
                   'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
                   '<path d="M3 3l18 18"/><path d="M10.6 10.6a3 3 0 0 0 4.2 4.2"/>'
                   '<path d="M9.4 5.2A10.9 10.9 0 0 1 12 5c6.5 0 10 7 10 7a17.6 17.6 0 0 1-3.1 4.2"/>'
                   '<path d="M6.2 6.2A17.7 17.7 0 0 0 2 12s3.5 7 10 7c1.1 0 2.1-.2 3.1-.5"/></svg>')


def _pw_input(input_id, name, placeholder):
    return ('<div class="pwwrap">'
            '<input id="%s" name="%s" type="text" maxlength="128" placeholder="%s" required>'
            '<button type="button" class="pwtoggle" data-target="%s" aria-label="隐藏密码" '
            'title="点击隐藏密码">%s%s</button>'
            '</div>') % (input_id, name, html.escape(placeholder), input_id,
                         _SVG_EYE_OPEN, _SVG_EYE_CLOSED)


_AUTH_JS = """
<script>
(function(){
  var eyes=document.querySelectorAll('.pwtoggle');
  for(var i=0;i<eyes.length;i++){
    (function(btn){
      var inp=document.getElementById(btn.getAttribute('data-target'));
      if(!inp) return;
      btn.addEventListener('click', function(){
        if(inp.type==='password'){
          inp.type='text';
          btn.classList.remove('off');
          btn.setAttribute('aria-label','隐藏密码');
          btn.setAttribute('title','点击隐藏密码');
        } else {
          inp.type='password';
          btn.classList.add('off');
          btn.setAttribute('aria-label','显示密码');
          btn.setAttribute('title','点击显示密码');
        }
      });
    })(eyes[i]);
  }
})();
</script>
"""


def render_login(msg="", err="", username=""):
    body = ('<div class="authwrap"><section class="card authcard">'
            '<div class="auth-brand"><div class="auth-logo">千</div>'
            '<div><h1>小千千</h1><p>登录你的专属控制台</p></div></div>'
            + _banner(msg, err) + """
<form method="post" action="/login" autocomplete="off">
  <label for="lu">用户名</label>
  <input id="lu" name="username" type="text" maxlength="20" value="%s" placeholder="中文 / 字母 / 数字 / 下划线" required autofocus>
  <label for="lp">密码</label>
  %s
  <button class="btn authbtn" type="submit">登录</button>
</form>
<p class="authswitch">没有账号？<a href="/register">去注册</a></p>
<p class="authnote">密码默认显示，点右侧小眼睛可隐藏</p>
</section></div>
""" % (html.escape(username), _pw_input("lp", "password", "输入密码")) + _AUTH_JS)
    return _page("小千千 · 登录", body)


def render_register(msg="", err="", username="", display_name=""):
    body = ('<div class="authwrap"><section class="card authcard">'
            '<div class="auth-brand"><div class="auth-logo">千</div>'
            '<div><h1>注册账号</h1><p>创建属于你的小千千空间</p></div></div>'
            + _banner(msg, err) + """
<form id="regform" method="post" action="/register" autocomplete="off">
  <label for="ru">用户名</label>
  <input id="ru" name="username" type="text" maxlength="20" value="%s" placeholder="2–20 位，中文 / 字母 / 数字 / 下划线" required autofocus>
  <label for="rn">昵称（可选）</label>
  <input id="rn" name="display_name" type="text" maxlength="30" value="%s" placeholder="想让她怎么叫你">
  <label for="rp">密码（默认显示，可点小眼睛隐藏）</label>
  %s
  <label for="rp2">再输一遍密码（双层验证，防止记错）</label>
  %s
  <p id="pwhint" class="muted" style="color:#c0392b;min-height:18px"></p>
  <button class="btn authbtn" type="submit">注册并进入</button>
</form>
<p class="authswitch">已有账号？<a href="/login">去登录</a></p>
<p class="authnote">密码至少 6 位；第一个注册的账号会继承本机原有数据</p>
</section></div>
<script>
(function(){
  var f=document.getElementById('regform');
  if(!f) return;
  var a=document.getElementById('rp'), b=document.getElementById('rp2'), h=document.getElementById('pwhint');
  function upd(){
    if(a.value && b.value && a.value!==b.value){ h.textContent='两个密码还不一致'; }
    else if(a.value && b.value){ h.textContent='两个密码一致'; h.style.color='#1d7a5c'; return; }
    else { h.textContent=''; }
    h.style.color='#c0392b';
  }
  a.addEventListener('input', upd);
  b.addEventListener('input', upd);
  f.addEventListener('submit', function(e){
    if(a.value!==b.value){ e.preventDefault(); h.style.color='#c0392b'; h.textContent='两个密码不一致，请重新输入'; }
  });
})();
</script>
""" % (html.escape(username), html.escape(display_name),
       _pw_input("rp", "password", "至少 6 位"),
       _pw_input("rp2", "password2", "必须和上面完全一致")) + _AUTH_JS)
    return _page("小千千 · 注册", body)


def _fmt_seen(ts):
    if not ts:
        return "从未连接"
    d = max(0, int(time.time() - ts))
    if d < 10:
        return "刚刚"
    if d < 60:
        return "%d 秒前" % d
    if d < 3600:
        return "%d 分钟前" % (d // 60)
    if d < 86400:
        return "%d 小时前" % (d // 3600)
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


def _key_input(name, label, hint_text, secret=True, value="", note=""):
    t = "password" if secret else "text"
    ph = "已保存，留空保持不变" if (secret and hint_text) else (hint_text or "")
    val = (" value=\"%s\"" % html.escape(value)) if (value and not secret) else ""
    return ("<label for=\"k_%s\">%s</label>"
            "<input id=\"k_%s\" name=\"%s\" type=\"%s\" maxlength=\"400\" autocomplete=\"off\" "
            "placeholder=\"%s\"%s>"
            "<p class=\"muted\">%s%s</p>") % (
        name, html.escape(label), name, name, t, html.escape(ph), val,
        html.escape(note), (" 当前：" + html.escape(hint_text)) if hint_text else "")


def render_account(user, msg="", err="", new=False, lan_url=""):
    ks = accounts.key_status(user["id"])
    devs = accounts.list_devices(user["id"])
    uname = user["username"]
    uenc = quote(uname, safe="")
    body = _hero("账号中心 · %s" % uname)
    body += ("<div class=\"topbar\"><div><span class=\"chip%s\">%s</span> "
             "%s</div><form method=\"post\" action=\"/logout\"><button class=\"btn ghost small\" type=\"submit\">退出登录</button></form></div>"
             % (" owner" if user["is_owner"] else "",
                html.escape(uname) + (" · 主人" if user["is_owner"] else ""),
                "<span class=\"muted\">" + html.escape(user["display_name"]) + "</span>" if user["display_name"] else ""))
    if new:
        msg = msg or "注册成功！先填好 API Key，再去你的网站或配对小千千。"
    body += _banner(msg, err)

    body += ("<section class=\"card\"><h2>我的网站</h2>"
             "<p>你的专属控制台地址：<code>/u/%s/</code>。登录状态访问 <a href=\"/u/%s/\">/u/%s/</a> 即可聊天、调音量、放歌、管账本、看状态。</p>"
             "<p class=\"muted\">数据目录：%s（%s）。别的账号看不到、也改不了你的数据。</p>"
             "<div class=\"row\"><a class=\"btn\" href=\"/u/%s/\">打开我的小千千控制台</a></div></section>"
             % (html.escape(uname), html.escape(uenc), html.escape(uname),
                "server/（沿用原有单机数据）" if user["is_owner"] else "server/users/" + html.escape(uname),
                "主人账号" if user["is_owner"] else "独立空间", html.escape(uenc)))

    body += "<section class=\"card\"><h2>API Key 设置</h2>"
    body += ("<p>每个账号用自己的 Key，互不共用。Key 只保存在本机 <code>server/accounts.db</code>，"
             "不会写进网页、日志或固件；保存后会自动重启你的小千千大脑使新配置生效。</p>")
    body += "<form method=\"post\" action=\"/account/keys\" autocomplete=\"off\">"
    body += _key_input("DASHSCOPE_API_KEY", "通义千问 DashScope API Key（必填）",
                       ks["DASHSCOPE_API_KEY"]["hint"], True,
                       note="语音识别、对话大模型、语音合成都用它。在阿里云百炼 / DashScope 控制台创建，通常以 sk- 开头。")
    body += _key_input("AMAP_KEY", "高德地图 Web 服务 Key（可选）",
                       ks["AMAP_KEY"]["hint"], True,
                       note="用于导航、附近查询等技能；不填则这些技能不可用，其余功能照常。")
    body += _key_input("QWEN_MODEL", "对话模型（可选覆盖）", "",
                       False, ks["QWEN_MODEL"]["value"], "留空使用默认 qwen-plus-character。")
    body += _key_input("QWEN_URL", "对话接口地址（可选覆盖）", "",
                       False, ks["QWEN_URL"]["value"], "留空使用默认 DashScope 兼容接口。")
    body += _key_input("TTS_MODEL", "语音合成模型（可选覆盖）", "",
                       False, ks["TTS_MODEL"]["value"], "留空使用默认 qwen3-tts-flash。")
    body += "<div class=\"row\"><button class=\"btn\" type=\"submit\">保存并重启我的小千千大脑</button></div></form>"
    if ks["DASHSCOPE_API_KEY"]["set"] or ks["AMAP_KEY"]["set"]:
        body += ("<form method=\"post\" action=\"/account/keys/clear\" onsubmit=\"return confirm('清空已保存的 API Key？清空后语音识别和对话会不可用，直到重新填写。')\">"
                 "<div class=\"row\"><button class=\"btn ghost small\" type=\"submit\">清空已保存的 API Key</button></div></form>")
    body += "</section>"

    body += "<section class=\"card\"><h2>我的小千千（设备配对）</h2>"
    body += ("<p>生成一个设备令牌，把它填进板子的 <code>firmware_mp/config.py</code> 的 <code>TOKEN = \"...\"</code> "
             "并重新上传 / 运行固件。之后板子的语音、对话、记忆、账本、提醒、音量和放歌都会自动路由到这个账号；"
             "没填 TOKEN 的旧板子会连到主人账号。</p>")
    body += ("<p>板子里的 <code>HOST</code> 填这台电脑的局域网 IP（当前：<code>%s</code>），<code>PORT</code> 填 <code>8000</code>。</p>"
             % html.escape(lan_url or "电脑 IP"))
    body += ("<form method=\"post\" action=\"/account/device/new\" autocomplete=\"off\">"
             "<label for=\"dname\">设备名称（方便区分多块板子）</label>"
             "<input id=\"dname\" name=\"name\" type=\"text\" maxlength=\"30\" placeholder=\"例如：桌上的小千千\">"
             "<div class=\"row\"><button class=\"btn\" type=\"submit\">生成设备令牌</button></div></form>")
    if not devs:
        body += "<p class=\"muted\" style=\"margin-top:12px\">还没有设备令牌。</p>"
    for d in devs:
        body += ("<div class=\"dev\"><div class=\"dev-head\"><div><b>%s</b> <span class=\"muted\">· 创建于 %s · 最近连接：%s</span></div>"
                 "<form method=\"post\" action=\"/account/device/revoke\" onsubmit=\"return confirm('撤销这个设备令牌？对应板子会立刻断开。')\">"
                 "<input type=\"hidden\" name=\"token\" value=\"%s\">"
                 "<button class=\"btn danger small\" type=\"submit\">撤销</button></form></div>"
                 "<input class=\"tok\" type=\"text\" readonly onclick=\"this.select()\" value=\"%s\" aria-label=\"设备令牌\"></div>"
                 % (html.escape(d["name"] or "未命名设备"),
                    time.strftime("%Y-%m-%d %H:%M", time.localtime(d["created_at"])),
                    html.escape(_fmt_seen(d["last_seen"])),
                    html.escape(d["token"]), html.escape(d["token"])))
    body += ("<p class=\"muted\" style=\"margin-top:14px\">配对示例（firmware_mp/config.py）：</p>"
             "<pre>TOKEN = \"&lt;上面复制的令牌&gt;\"</pre></section>")
    return _page("小千千 · 账号中心", body)


def render_error(title, text):
    body = _hero("出错了")
    body += ("<section class=\"card\"><h2>%s</h2><p>%s</p>"
             "<div class=\"row\"><a class=\"btn\" href=\"/\">回到首页</a></div></section>"
             % (html.escape(title), html.escape(text)))
    return _page(title, body)


def beacon_loop():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    while True:
        try:
            for ip, bcast in broadcast_targets():
                try:
                    s.sendto(("BRAIN:%s" % ip).encode(), (bcast, UDP_PORT))
                except Exception:
                    pass
        except Exception:
            pass
        time.sleep(1.5)


# ------------------------------------------------------------------ HTTP
class PortalHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, fmt, *args):
        msg = fmt % args
        if "/cmd" in msg or "/status" in msg:
            return
        print("[portal] %s - %s" % (self.address_string(), msg), flush=True)

    # ---- response helpers
    def _send_bytes(self, code, ctype, body):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_html(self, body, code=200):
        self._send_bytes(code, "text/html; charset=utf-8", body)

    def _send_json(self, obj, code=200):
        self._send_bytes(code, "application/json; charset=utf-8",
                         json.dumps(obj, ensure_ascii=False))

    def _redirect(self, location, cookie=None, clear_cookie=False):
        self.send_response(303)
        self.send_header("Location", location)
        if cookie is not None:
            self.send_header("Set-Cookie", "%s=%s; Path=/; HttpOnly; SameSite=Lax; Max-Age=%d"
                             % (COOKIE_NAME, cookie, accounts.SESSION_TTL))
        elif clear_cookie:
            self.send_header("Set-Cookie", "%s=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
                             % COOKIE_NAME)
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ---- request helpers
    def _cookie_token(self):
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                if k.strip() == COOKIE_NAME:
                    return v.strip()
        return ""

    def _session_user(self):
        return accounts.session_user(self._cookie_token())

    def _read_body(self, limit=16 * 1024 * 1024):
        te = (self.headers.get("Transfer-Encoding") or "").lower()
        if "chunked" in te:
            buf = bytearray()
            while True:
                line = self.rfile.readline(65536)
                if not line:
                    break
                size_s = line.split(b";")[0].strip()
                size = int(size_s or b"0", 16)
                if size == 0:
                    while True:
                        t = self.rfile.readline(65536)
                        if t in (b"", b"\r\n", b"\n"):
                            break
                    break
                data = self.rfile.read(size)
                self.rfile.read(2)
                buf += data
                if len(buf) > limit:
                    raise ValueError("body too large")
            return bytes(buf)
        try:
            n = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            n = 0
        if n <= 0:
            return b""
        if n > limit:
            raise ValueError("body too large")
        return self.rfile.read(n)

    def _form(self):
        body = self._read_body(limit=1024 * 1024)
        qs = parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True)
        return {k: (v[0] if v else "") for k, v in qs.items()}

    # ---- proxy
    def _relay(self, resp, conn):
        try:
            self.send_response(resp.status, resp.reason)
            for k, v in resp.getheaders():
                if k.lower() in ("connection", "transfer-encoding", "server", "date", "keep-alive"):
                    continue
                self.send_header(k, v)
            if resp.getheader("Content-Length") is None:
                self.send_header("Connection", "close")
            self.end_headers()
            if self.command != "HEAD":
                while True:
                    chunk = resp.read(16384)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        finally:
            try:
                resp.close()
            except Exception:
                pass
            try:
                conn.close()
            except Exception:
                pass

    def _proxy_stream(self, port, target, ctype):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
        done = False
        try:
            conn.putrequest("POST", target)
            conn.putheader("Content-Type", ctype or "audio/pcm")
            conn.putheader("Transfer-Encoding", "chunked")
            conn.endheaders()
            while True:
                line = self.rfile.readline(65536)
                if not line:
                    break
                size = int(line.split(b";")[0].strip() or b"0", 16)
                if size == 0:
                    while True:
                        t = self.rfile.readline(65536)
                        if t in (b"", b"\r\n", b"\n"):
                            break
                    conn.send(b"0\r\n\r\n")
                    done = True
                    break
                data = self.rfile.read(size)
                self.rfile.read(2)
                conn.send(b"%x\r\n" % len(data))
                conn.send(data)
                conn.send(b"\r\n")
            if not done:
                conn.close()
                return
            resp = conn.getresponse()
        except Exception as e:
            try:
                conn.close()
            except Exception:
                pass
            self._send_json({"ok": 0, "err": "worker stream error: %s" % e}, 502)
            return
        self._relay(resp, conn)

    def _proxy(self, user, target, method="GET", body=None, ctype=None, range_h=None,
               stream=False):
        try:
            port = WM.ensure(user)
        except WorkerError as e:
            self._send_json({"ok": 0, "err": str(e)}, 502)
            return
        if stream:
            self._proxy_stream(port, target, ctype)
            return
        headers = {}
        if ctype:
            headers["Content-Type"] = ctype
        if range_h:
            headers["Range"] = range_h
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
        try:
            conn.request(method, target, body=body, headers=headers)
            resp = conn.getresponse()
        except Exception as e:
            try:
                conn.close()
            except Exception:
                pass
            self._send_json({"ok": 0, "err": "worker unreachable: %s" % e}, 502)
            return
        self._relay(resp, conn)

    def _board_user(self, query):
        qs = parse_qs(query, keep_blank_values=True)
        token = (qs.get("token") or [""])[0].strip()
        if token:
            user, dev = accounts.device_user(token)
            if not user:
                return None, None, None, "invalid token"
            accounts.touch_device(token)
            return user, dev, token, None
        user = accounts.owner()
        if not user:
            return None, None, None, "no owner registered yet"
        return user, None, "", None

    def _target_with_query(self, path, query):
        return path + ("?" + query if query else "")

    # ---- GET
    def do_GET(self):
        u = urlsplit(self.path)
        path, query = u.path, u.query
        if path == "/favicon.ico":
            self._send_bytes(204, "image/x-icon", b"")
            return
        if path in ("/", "/index.html"):
            user = self._session_user()
            if user:
                self._redirect(_user_url(user["username"]))
            else:
                qs = parse_qs(query)
                self._send_html(render_login(err=(qs.get("err") or [""])[0],
                                             msg=(qs.get("msg") or [""])[0]))
            return
        if path == "/login":
            user = self._session_user()
            if user:
                self._redirect(_user_url(user["username"]))
            else:
                self._send_html(render_login())
            return
        if path == "/register":
            user = self._session_user()
            if user:
                self._redirect(_user_url(user["username"]))
            else:
                self._send_html(render_register())
            return
        if path == "/logout":
            accounts.delete_session(self._cookie_token())
            self._redirect("/", clear_cookie=True)
            return
        if path == "/account":
            user = self._session_user()
            if not user:
                self._redirect("/")
                return
            qs = parse_qs(query)
            self._send_html(render_account(
                user,
                msg=(qs.get("msg") or [""])[0],
                err=(qs.get("err") or [""])[0],
                new=(qs.get("new") or [""])[0] == "1",
                lan_url=local_ip()))
            return
        if path.startswith("/u/"):
            self._handle_user_proxy("GET", path, query)
            return
        if path in BOARD_GET:
            user, dev, token, err = self._board_user(query)
            if err:
                self._send_json({"ok": 0, "err": err}, 403 if err == "invalid token" else 404)
                return
            self._proxy(user, self._target_with_query(path, query), "GET")
            return
        if path.startswith("/audio/"):
            user, dev, token, err = self._board_user(query)
            if err:
                self._send_json({"ok": 0, "err": err}, 403 if err == "invalid token" else 404)
                return
            self._proxy(user, self._target_with_query(path, query), "GET",
                        range_h=self.headers.get("Range"))
            return
        self._send_html(render_error("找不到页面", "地址 %s 不存在。" % path), 404)

    def _handle_user_proxy(self, method, path, query):
        parts = path.split("/", 3)
        if len(parts) < 3 or not parts[2]:
            self._send_error_json("bad user path", 404)
            return
        username = unquote(parts[2]).lower()
        rest = parts[3] if len(parts) > 3 else ""
        if len(parts) == 3 or (path == "/u/" + parts[2]):
            # no trailing slash -> relative asset/API paths would break
            user = self._session_user()
            if not user:
                self._redirect("/")
                return
            if user["username"] != username:
                self._send_error_json("forbidden", 403)
                return
            self._redirect(_user_url(username) + (("?" + query) if query else ""))
            return
        user = self._session_user()
        if not user:
            tail = rest.split("/", 1)[0]
            if tail in ("status", "history", "settings", "persona", "memory",
                        "reminders", "ledger", "volume", "web", "text", "reset",
                        "profiles", "voice"):
                self._send_json({"ok": 0, "err": "login required"}, 401)
            else:
                self._redirect("/")
            return
        if user["username"] != username:
            self._send_error_json("forbidden: this is not your workspace", 403)
            return
        if rest == "profiles" or rest.startswith("profiles/") or rest == "voice/key":
            self._handle_user_extra(method, user, rest)
            return
        target = self._target_with_query("/" + rest, query)
        if method == "GET":
            self._proxy(user, target, "GET", range_h=self.headers.get("Range"))
            return
        te = (self.headers.get("Transfer-Encoding") or "").lower()
        if rest == "voice/stream" and "chunked" in te:
            self._proxy(user, target, "POST", stream=True, ctype=self.headers.get("Content-Type"))
            return
        try:
            body = self._read_body()
        except ValueError as e:
            self._send_json({"ok": 0, "err": str(e)}, 413)
            return
        self._proxy(user, target, "POST", body=body, ctype=self.headers.get("Content-Type"))

    def _send_error_json(self, err, code):
        self._send_json({"ok": 0, "err": err}, code)

    # ---- POST
    def do_POST(self):
        u = urlsplit(self.path)
        path, query = u.path, u.query
        if path in BOARD_POST:
            self._handle_board_post(path, query)
            return
        if path in ("/register", "/login"):
            self._handle_auth(path)
            return
        if path == "/logout":
            accounts.delete_session(self._cookie_token())
            self._redirect("/", clear_cookie=True)
            return
        if path.startswith("/account/"):
            self._handle_account_post(path)
            return
        if path.startswith("/u/"):
            self._handle_user_proxy("POST", path, query)
            return
        self._send_json({"ok": 0, "err": "not found"}, 404)

    def _handle_board_post(self, path, query):
        user, dev, token, err = self._board_user(query)
        if err:
            try:
                self._read_body(limit=1024 * 1024)
            except Exception:
                pass
            self._send_json({"ok": 0, "err": err}, 403 if err == "invalid token" else 404)
            return
        target = self._target_with_query(path, query)
        te = (self.headers.get("Transfer-Encoding") or "").lower()
        if path == "/voice/stream" and "chunked" in te:
            self._proxy(user, target, "POST", stream=True, ctype=self.headers.get("Content-Type"))
            return
        try:
            body = self._read_body()
        except ValueError as e:
            self._send_json({"ok": 0, "err": str(e)}, 413)
            return
        self._proxy(user, target, "POST", body=body, ctype=self.headers.get("Content-Type"))

    def _handle_auth(self, path):
        form = self._form()
        username = form.get("username", "")
        password = form.get("password", "")
        try:
            if path == "/register":
                password2 = form.get("password2", "")
                if not password2:
                    raise accounts.AccountError("请再输一遍密码，完成双层验证")
                if password != password2:
                    raise accounts.AccountError("两次输入的密码不一致，请重新输入")
                user = accounts.register(username, password, form.get("display_name", ""))
                token = accounts.create_session(user["id"])
                self._redirect(_user_url(user["username"]), cookie=token)
                return
            user = accounts.login(username, password)
            if not user:
                self._send_html(render_login(err="用户名或密码不对，再试一次。",
                                             username=username))
                return
            token = accounts.create_session(user["id"])
            self._redirect(_user_url(user["username"]), cookie=token)
        except accounts.AccountError as e:
            if path == "/register":
                self._send_html(render_register(
                    err=str(e), username=username, display_name=form.get("display_name", "")))
            else:
                self._send_html(render_login(err=str(e), username=username))

    def _json_body(self):
        raw = self._read_body(limit=1024 * 1024).decode("utf-8", "replace")
        try:
            obj = json.loads(raw or "{}")
        except Exception:
            obj = None
        return obj if isinstance(obj, dict) else {}

    def _send_profiles(self, user, extra=None):
        uid = user["id"]
        pub = model_profiles.public_store(user["data_dir"])
        out = {"ok": 1, **pub,
               "providers": model_profiles.PROVIDERS,
               "protocol": model_profiles.PROTOCOL,
               "dashscope_key": accounts.key_status(uid)["DASHSCOPE_API_KEY"]}
        if extra:
            out.update(extra)
        self._send_json(out)

    def _handle_user_extra(self, method, user, rest):
        uid = user["id"]
        data_dir = user["data_dir"]
        if method == "GET" and rest == "profiles":
            self._send_profiles(user)
            return
        if method != "POST":
            self._send_json({"ok": 0, "err": "not found"}, 404)
            return
        obj = self._json_body()
        if rest == "profiles/save":
            try:
                pid = model_profiles.save(data_dir, obj)
            except model_profiles.ProfileError as e:
                self._send_json({"ok": 0, "err": str(e)})
                return
            self._send_profiles(user, {"id": pid, "msg": "模型档案已保存"})
            return
        if rest == "profiles/test":
            existing = None
            pid = str(obj.get("id") or "").strip()
            if pid:
                raw = model_profiles.load(data_dir)
                existing = next((p for p in raw["profiles"] if p["id"] == pid), None)
            try:
                res = model_profiles.test_connection(obj, existing=existing)
            except model_profiles.ProfileError as e:
                self._send_json({"ok": 0, "err": str(e)})
                return
            self._send_json({"ok": 1, **res})
            return
        if rest == "profiles/delete":
            try:
                model_profiles.delete(data_dir, str(obj.get("id") or ""))
            except model_profiles.ProfileError as e:
                self._send_json({"ok": 0, "err": str(e)})
                return
            self._send_profiles(user, {"msg": "模型档案已删除"})
            return
        if rest == "profiles/default":
            try:
                model_profiles.set_default(data_dir, str(obj.get("id") or ""))
            except model_profiles.ProfileError as e:
                self._send_json({"ok": 0, "err": str(e)})
                return
            self._send_profiles(user, {"msg": "已设为默认模型档案"})
            return
        if rest == "voice/key":
            before = accounts.keys_for(uid)
            if obj.get("clear"):
                accounts.clear_keys(uid, ["DASHSCOPE_API_KEY"])
            else:
                key = str(obj.get("DASHSCOPE_API_KEY") or "").strip()
                if not key:
                    self._send_json({"ok": 0, "err": "请填写 DashScope API Key"})
                    return
                accounts.update_keys(uid, {"DASHSCOPE_API_KEY": key})
            changed = before != accounts.keys_for(uid)
            warn = ""
            restarted = False
            if changed:
                try:
                    WM.restart(user)
                    restarted = True
                except WorkerError as e:
                    warn = "已保存，但语音大脑重启失败：%s" % e
            ks = accounts.key_status(uid)["DASHSCOPE_API_KEY"]
            msg = warn or ("DashScope Key 已保存" if not obj.get("clear") else "DashScope Key 已清除")
            self._send_json({"ok": 1, "dashscope_key": ks, "restarted": restarted,
                             "msg": msg, "warn": warn})
            return
        self._send_json({"ok": 0, "err": "not found"}, 404)

    def _handle_account_post(self, path):
        user = self._session_user()
        if not user:
            self._redirect("/")
            return
        uid = user["id"]
        if path == "/account/keys":
            form = self._form()
            before = accounts.keys_for(uid)
            try:
                accounts.update_keys(uid, {k: form.get(k, "") for k in accounts.KEY_FIELDS})
            except Exception as e:
                self._redirect("/account?" + urlencode({"err": "保存失败：%s" % e}))
                return
            if before == accounts.keys_for(uid):
                self._redirect("/account?" + urlencode({"msg": "Key 没有变化"}))
                return
            try:
                WM.restart(user)
                msg = "API Key 已保存，你的小千千大脑已用新配置重启"
            except WorkerError as e:
                msg = "API Key 已保存，但重启大脑失败：%s（可查看 users/%s/worker.log）" % (e, user["username"])
            self._redirect("/account?" + urlencode({"msg": msg}))
            return
        if path == "/account/keys/clear":
            self._read_body(limit=1024 * 1024)
            accounts.update_keys(uid, {}, clear_secrets=True)
            try:
                WM.restart(user)
                msg = "已清空 API Key 并重启大脑"
            except WorkerError as e:
                msg = "已清空 API Key，但重启大脑失败：%s" % e
            self._redirect("/account?" + urlencode({"msg": msg}))
            return
        if path == "/account/device/new":
            form = self._form()
            try:
                accounts.create_device(uid, form.get("name", "") or "小千千")
            except accounts.AccountError as e:
                self._redirect("/account?" + urlencode({"err": str(e)}))
                return
            self._redirect("/account?" + urlencode({"msg": "已生成设备令牌：复制下面那串填到板子 config.py 的 TOKEN 里"}))
            return
        if path == "/account/device/revoke":
            form = self._form()
            ok = accounts.revoke_device(uid, form.get("token", ""))
            self._redirect("/account?" + urlencode({"msg": "已撤销设备令牌" if ok else "没找到这个设备令牌"}))
            return
        self._send_json({"ok": 0, "err": "not found"}, 404)


def main():
    print("=" * 56, flush=True)
    print("TEST-SITE portal starting (local IP http://%s:%d)" % (local_ip(), PORT), flush=True)
    print("  listen  : %s:%d  (LAN ip %s)" % (HOST, PORT, local_ip()), flush=True)
    print("  accounts: %s" % accounts.DB_PATH, flush=True)
    print("  users   : %s  (owner data: %s)" % (accounts.USERS_DIR, accounts.LEGACY_DIR), flush=True)
    print("  workers : 127.0.0.1:%d+  (one brain.py per user)" % WM.base_port, flush=True)
    print("=" * 56, flush=True)
    if os.environ.get("PORTAL_NO_BEACON") != "1":
        threading.Thread(target=beacon_loop, daemon=True).start()
    owner = accounts.owner()
    if owner:
        def _warm_owner():
            try:
                WM.ensure(owner)
                print("[portal] owner worker ready", flush=True)
            except Exception as e:
                print("[portal] owner worker fail: %s" % e, flush=True)
        threading.Thread(target=_warm_owner, daemon=True).start()
    srv = ThreadingHTTPServer((HOST, PORT), PortalHandler)
    srv.daemon_threads = True
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("bye", flush=True)
    finally:
        WM.shutdown_all()


if __name__ == "__main__":
    main()
