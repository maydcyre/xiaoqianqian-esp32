# -*- coding: utf-8 -*-
"""End-to-end tests for the multi-user portal (accounts, isolation, board token routing, volume).

Runs portal.py as a subprocess against temp dirs (no legacy data or real API keys touched):
    tools/.venv/Scripts/python.exe tools/test_portal.py
"""
import http.client
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, urlencode

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "server"
PY = sys.executable

FAILS = []


def check(cond, label, extra=""):
    print(("  ok   " if cond else "  FAIL ") + label + ((" :: " + str(extra)) if (extra and not cond) else ""))
    if not cond:
        FAILS.append(label)


def free_port_base():
    for base in range(8600, 9000, 20):
        socks = []
        ok = True
        for p in range(base, base + 12):
            s = socket.socket()
            try:
                s.bind(("127.0.0.1", p))
                socks.append(s)
            except OSError:
                ok = False
                break
        for s in socks:
            s.close()
        if ok:
            return base
    raise RuntimeError("no free port range")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Browser:
    def __init__(self, host, port):
        self.host = host
        self.port = port
        self.cookie = ""

    def req(self, method, path, body=None, headers=None, timeout=60):
        h = dict(headers or {})
        if self.cookie:
            h["Cookie"] = self.cookie
        if isinstance(body, str):
            body = body.encode("utf-8")
        conn = http.client.HTTPConnection(self.host, self.port, timeout=timeout)
        try:
            conn.request(method, path, body=body, headers=h)
            r = conn.getresponse()
            data = r.read()
            hdrs = {k.lower(): v for k, v in r.getheaders()}
            sc = r.getheader("Set-Cookie")
        finally:
            conn.close()
        if sc:
            m = re.match(r"(qqsid=[^;]*)", sc)
            if m:
                self.cookie = m.group(1)
        return r.status, hdrs, data.decode("utf-8", "replace"), sc

    def get(self, path):
        return self.req("GET", path)

    def get_json(self, path):
        st, hdrs, body, _ = self.get(path)
        try:
            return st, json.loads(body)
        except Exception:
            return st, None

    def post_form(self, path, fields, headers=None):
        h = {"Content-Type": "application/x-www-form-urlencoded"}
        h.update(headers or {})
        return self.req("POST", path, urlencode(fields), headers=h)

    def post_json(self, path, obj):
        st, hdrs, body, sc = self.req("POST", path, json.dumps(obj).encode("utf-8"),
                                      headers={"Content-Type": "application/json"})
        try:
            return st, json.loads(body)
        except Exception:
            return st, None


def chunked_post(host, port, path, chunks, headers=None):
    conn = http.client.HTTPConnection(host, port, timeout=60)
    h = dict(headers or {})
    conn.putrequest("POST", path)
    for k, v in h.items():
        conn.putheader(k, v)
    conn.putheader("Transfer-Encoding", "chunked")
    conn.endheaders()
    for c in chunks:
        conn.send(("%x\r\n" % len(c)).encode())
        conn.send(c)
        conn.send(b"\r\n")
    conn.send(b"0\r\n\r\n")
    r = conn.getresponse()
    data = r.read()
    conn.close()
    return r.status, data.decode("utf-8", "replace")


def tokens_from_account(html_text):
    return re.findall(r'class="tok"[^>]*value="([^"]+)"', html_text)


class MockLLMHandler(BaseHTTPRequestHandler):
    calls = []

    def log_message(self, fmt, *args):
        return

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n)
        try:
            obj = json.loads(raw.decode("utf-8", "replace"))
        except Exception:
            obj = {}
        MockLLMHandler.calls.append({
            "path": self.path,
            "auth": self.headers.get("Authorization"),
            "body": obj,
        })
        if obj.get("model") == "bad-model":
            body = json.dumps({"error": {"message": "invalid api key"}}).encode("utf-8")
            self.send_response(401)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        body = json.dumps({"choices": [{"message": {"role": "assistant", "content": "连接成功"}}]},
                          ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def kill_pid_file(p):
    try:
        pid = int(Path(p).read_text().strip())
    except Exception:
        return
    try:
        os.kill(pid, 9)
    except Exception:
        pass


def main():
    tmp = Path(tempfile.mkdtemp(prefix="qq_portal_"))
    legacy = tmp / "legacy"
    users = tmp / "users"
    (legacy / "cache").mkdir(parents=True)
    users.mkdir(parents=True)
    (legacy / "settings.json").write_text(json.dumps(
        {"city": "保定", "voice": "Cherry", "music_dir": ""}, ensure_ascii=False), encoding="utf-8")
    (legacy / "persona.txt").write_text("测试用旧人设：王大爷", encoding="utf-8")
    (legacy / ".env").write_text(
        "DASHSCOPE_API_KEY=sk-legacy-dummy-0000\nAMAP_KEY=amap-legacy-9999\n", encoding="utf-8")
    (legacy / "cache" / "tts_test.wav").write_bytes(b"RIFF" + b"\0" * 120)

    portal_port = free_port()
    wbase = free_port_base()
    mock_port = free_port()
    mock_srv = ThreadingHTTPServer(("127.0.0.1", mock_port), MockLLMHandler)
    threading.Thread(target=mock_srv.serve_forever, daemon=True).start()
    mock_url = "http://127.0.0.1:%d/v1" % mock_port

    env = dict(os.environ)
    for k in ("DASHSCOPE_API_KEY", "AMAP_KEY", "QWEN_URL", "QWEN_MODEL", "TTS_MODEL",
              "TTS_VOICE", "ASR_MODE"):
        env.pop(k, None)
    env.update({
        "PORTAL_PORT": str(portal_port),
        "PORTAL_HOST": "127.0.0.1",
        "PORTAL_NO_BEACON": "1",
        "PORTAL_WORKER_PORT_BASE": str(wbase),
        "PORTAL_WORKER_TIMEOUT": "30",
        "QIANQIAN_ACCOUNTS_DB": str(tmp / "accounts.db"),
        "QIANQIAN_USERS_DIR": str(users),
        "QIANQIAN_LEGACY_DIR": str(legacy),
        "QIANQIAN_NO_WARM": "1",
        "QIANQIAN_NO_ENVFILE": "1",
        "ASR_HEDGE_MS": "0",
        "PYTHONUNBUFFERED": "1",
    })
    logf = open(tmp / "portal.log", "wb")
    proc = subprocess.Popen([PY, "-u", "-X", "utf8", str(SERVER / "portal.py")],
                            cwd=str(SERVER), env=env, stdout=logf, stderr=subprocess.STDOUT)

    def tail_log():
        try:
            return (tmp / "portal.log").read_text(encoding="utf-8", errors="replace")[-1500:]
        except Exception:
            return ""

    try:
        host = "127.0.0.1"
        base = Browser(host, portal_port)
        ok = False
        for _ in range(120):
            if proc.poll() is not None:
                break
            try:
                st, _, body, _ = base.get("/")
                if st == 200 and "登录你的专属控制台" in body:
                    ok = True
                    break
            except Exception:
                time.sleep(0.25)
        check(ok, "portal starts and serves landing page", tail_log())
        if not ok:
            return

        print("\n[0] separate login/register pages + visible double password")
        st, _, html_land, _ = base.get("/")
        check(st == 200 and "测试型官网" in html_land and "TEST" in html_land,
              "login page labelled as test site", st)
        check('id="lp" name="password" type="text"' in html_land,
              "login password input is visible (type=text)")
        check("去注册" in html_land and 'href="/register"' in html_land and "没有账号" in html_land,
              "login page links to register at the bottom")
        check("注册新账号" not in html_land and 'id="rp"' not in html_land and 'action="/register"' not in html_land,
              "login page does not embed the register form")
        check(html_land.count('class="pwtoggle"') == 1 and 'data-target="lp"' in html_land,
              "login password has exactly one eye toggle")
        st, _, html_reg, _ = base.get("/register")
        check(st == 200 and "测试型官网" in html_reg and "注册账号" in html_reg,
              "dedicated register page served", st)
        check('id="rp" name="password" type="text"' in html_reg
              and 'id="rp2" name="password2" type="text"' in html_reg,
              "register has two visible password inputs")
        check("去登录" in html_reg and 'href="/login"' in html_reg and "已有账号" in html_reg,
              "register page links back to login")
        check(html_reg.count('class="pwtoggle"') == 2
              and 'data-target="rp"' in html_reg and 'data-target="rp2"' in html_reg,
              "register password fields each have an eye toggle")
        check('id="lp"' not in html_reg and 'action="/login"' not in html_reg,
              "register page does not embed the login form")
        check('class="eye-open"' in html_reg and 'class="eye-closed"' in html_reg
              and "inp.type='password'" in html_reg and "inp.type='text'" in html_reg,
              "eye icons switch between visible text and hidden password")
        check("双层验证" in html_reg, "double password verification explained")
        st, _, html_mis, _ = Browser(host, portal_port).post_form("/register", {
            "username": "mismatch", "password": "secret123", "password2": "secret124",
            "display_name": "不一致"})
        check(st == 200 and "两次输入的密码不一致" in html_mis and "注册账号" in html_mis,
              "mismatched passwords rejected on register page", st)
        st, _, html_missing, _ = Browser(host, portal_port).post_form("/register", {
            "username": "single", "password": "secret123"})
        check(st == 200 and "请再输一遍密码" in html_missing, "missing second password rejected", st)
        db0 = sqlite3.connect(str(tmp / "accounts.db"))
        n_users = db0.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        db0.close()
        check(n_users == 0, "rejected registrations create no accounts", n_users)

        print("\n[1] owner registration imports legacy server data")
        alice = Browser(host, portal_port)
        st, hdrs, body, sc = alice.post_form("/register", {
            "username": "alice", "password": "secret123", "password2": "secret123",
            "display_name": "爱丽丝"})
        check(st == 303 and hdrs.get("location") == "/u/alice/", "register alice -> main chat page", (st, hdrs.get("location")))
        check("HttpOnly" in (sc or "") and "qqsid=" in (sc or ""), "session cookie HttpOnly set", sc)
        st, _, spa_a, _ = alice.get("/u/alice/")
        check(st == 200 and "chat-guide" in spa_a and "set-models" in spa_a,
              "registered user lands on SPA with chat guide + model settings", st)
        st, _, html_a, _ = alice.get("/account")
        check(st == 200 and "alice" in html_a and "alice · 主人" in html_a, "alice account page still shows owner chip")
        check("尾号 0000" in html_a and "sk-legacy-dummy-0000" not in html_a, "legacy DashScope key imported+masked")
        st, j_st = alice.get_json("/u/alice/status")
        check(j_st and j_st.get("chat_ready") is True, "owner legacy DashScope key enables chat without profile", j_st and j_st.get("chat_ready"))
        check("尾号 9999" in html_a and "amap-legacy-9999" not in html_a, "legacy AMap key imported+masked")
        check("TOKEN" in html_a and "firmware_mp/config.py" in html_a, "pairing instructions shown")

        st, j = alice.get_json("/u/alice/status")
        check(st == 200 and j and j.get("ok") == 1, "alice /u/alice/status via proxy", (st, j))
        check(j and j.get("city") == "保定", "alice inherited legacy city 保定", j.get("city") if j else None)
        check(j and j.get("online") is False and j.get("vol") == 50, "alice fresh board state offline/vol 50", j)
        st, _, persona_a, _ = alice.get("/u/alice/persona")
        check(st == 200 and "测试用旧人设" in persona_a, "alice inherited legacy persona")
        st, _, spa, _ = alice.get("/u/alice/")
        check(st == 200 and "小千千" in spa and "app.js" in spa, "alice SPA served under /u/alice/")
        st, _, js, _ = alice.get("/u/alice/app.js")
        check(st == 200 and "volLabel" in js and "postServiceJson" in js, "SPA app.js proxied")
        alice_log = (users / "alice" / "worker.log").read_text(encoding="utf-8", errors="replace")
        check("key: loaded" in alice_log, "alice worker loaded imported key")
        check("sk-legacy-dummy-0000" not in alice_log, "worker log never contains the key")

        print("\n[2] second user gets an isolated workspace")
        bob = Browser(host, portal_port)
        st, hdrs, _, _ = bob.post_form("/register", {
            "username": "bob", "password": "secret456", "password2": "secret456",
            "display_name": "鲍勃"})
        check(st == 303 and hdrs.get("location") == "/u/bob/", "register bob -> main chat page", (st, hdrs.get("location")))
        st, _, html_b, _ = bob.get("/account")
        check(st == 200 and "bob" in html_b and "bob · 主人" not in html_b, "bob is not owner")
        st, jb = bob.get_json("/u/bob/status")
        check(st == 200 and jb and jb.get("ok") == 1, "bob /u/bob/status via proxy", (st, jb))
        check(jb and jb.get("chat_ready") is False, "bob without key/model is not chat ready (guide card shows)", jb and jb.get("chat_ready"))
        check(jb and jb.get("city") == "唐山", "bob has default city, not legacy", jb.get("city") if jb else None)
        st, _, persona_b, _ = bob.get("/u/bob/persona")
        check(st == 200 and "测试用旧人设" not in persona_b and "傲娇的大小姐" in persona_b, "bob has default persona")
        bob_log = (users / "bob" / "worker.log").read_text(encoding="utf-8", errors="replace")
        check("key: MISSING!" in bob_log, "bob worker has no inherited legacy key")
        st, j = bob.post_json("/u/bob/settings", {"city": "上海"})
        check(st == 200 and j and j.get("ok") == 1, "bob saves own city", (st, j))
        st, jb2 = bob.get_json("/u/bob/status")
        st, ja2 = alice.get_json("/u/alice/status")
        check(jb2 and jb2.get("city") == "上海" and ja2 and ja2.get("city") == "保定", "settings isolated between users")

        print("\n[3] auth boundaries")
        st, j = bob.get_json("/u/alice/status")
        check(st == 403, "bob cannot read alice workspace (403)", st)
        st, j = base.get_json("/u/alice/status")
        check(st == 401, "anonymous API call rejected (401)", st)
        st, hdrs, _, _ = base.get("/u/alice/")
        check(st == 303 and hdrs.get("location") == "/", "anonymous page redirects to login", (st, hdrs.get("location")))
        st, hdrs, _, _ = bob.get("/u/bob")
        check(st == 303 and hdrs.get("location") == "/u/bob/", "missing trailing slash redirected", (st, hdrs.get("location")))

        print("\n[4] per-user API keys saved, masked and applied")
        st, hdrs, _, _ = bob.post_form("/account/keys", {
            "DASHSCOPE_API_KEY": "sk-bob-dummy-1111",
            "AMAP_KEY": "amap-bob-2222",
            "QWEN_MODEL": "qwen-max",
            "QWEN_URL": "",
            "TTS_MODEL": "",
            "DASHSCOPE_API_KEYX": "ignored"})
        check(st == 303 and hdrs.get("location", "").startswith("/account?msg="), "save keys redirects with msg", (st, hdrs.get("location")))
        st, _, html_b2, _ = bob.get("/account")
        check("尾号 1111" in html_b2 and "尾号 2222" in html_b2, "bob keys masked (tail shown)")
        check("sk-bob-dummy-1111" not in html_b2 and "amap-bob-2222" not in html_b2, "bob secrets not rendered")
        check('value="qwen-max"' in html_b2, "non-secret override shown in form")
        st, jb3 = bob.get_json("/u/bob/status")
        check(st == 200 and jb3 and jb3.get("ok") == 1, "bob worker back up after key restart")
        bob_log2 = (users / "bob" / "worker.log").read_text(encoding="utf-8", errors="replace")
        check(bob_log2.count("brain starting") >= 2, "bob worker was restarted with new keys")
        check(bob_log2.rfind("key: loaded") > bob_log2.find("key: MISSING!"), "bob worker now sees its own key")
        check("sk-bob-dummy-1111" not in bob_log2 and "amap-bob-2222" not in bob_log2, "bob key not logged")
        db = sqlite3.connect(str(tmp / "accounts.db"))
        db.row_factory = sqlite3.Row
        ra = db.execute("SELECT keys_json FROM users WHERE username='alice'").fetchone()
        rb = db.execute("SELECT keys_json FROM users WHERE username='bob'").fetchone()
        db.close()
        ka = json.loads(ra["keys_json"])
        kb = json.loads(rb["keys_json"])
        check(ka.get("DASHSCOPE_API_KEY") == "sk-legacy-dummy-0000" and kb.get("DASHSCOPE_API_KEY") == "sk-bob-dummy-1111",
              "keys stored separately per account")
        check(kb.get("QWEN_MODEL") == "qwen-max" and "QWEN_MODEL" not in ka, "model override isolated")

        print("\n[4b] model profiles: providers, connection test, masking, default, chat wiring")
        st, j = bob.get_json("/u/bob/profiles")
        check(st == 200 and j and j.get("ok") == 1 and j.get("profiles") == [] and j.get("protocol") == "chat/completions",
              "fresh user has no model profiles; only chat/completions exposed", (st, j))
        check([x["id"] for x in j.get("providers", [])] == ["qwen", "deepseek", "kimi", "zhipu", "custom"],
              "provider presets: 千问/DeepSeek/Kimi/智谱/自定义", j.get("providers"))
        check("1111" in (j.get("dashscope_key") or {}).get("hint", ""),
              "profile page reports masked DashScope key hint only", j.get("dashscope_key"))
        payload = {
            "provider": "custom", "name": "Bob 的测试模型", "api_key": "sk-chat-abcd",
            "base_url": mock_url, "protocol": "chat/completions",
            "models": ["mock-chat"], "model": "mock-chat",
        }
        MockLLMHandler.calls.clear()
        st, j = bob.post_json("/u/bob/profiles/test", payload)
        check(st == 200 and j and j.get("ok") == 1 and j.get("reply") == "连接成功" and j.get("model") == "mock-chat",
              "connection test works with form values (not saved)", (st, j))
        last = MockLLMHandler.calls[-1] if MockLLMHandler.calls else {}
        check(last.get("path") == "/v1/chat/completions" and last.get("auth") == "Bearer sk-chat-abcd"
              and (last.get("body") or {}).get("model") == "mock-chat",
              "connection test hits Base URL + /chat/completions with submitted key/model", last)
        st, j = bob.get_json("/u/bob/profiles")
        check(j and len(j.get("profiles", [])) == 0, "connection test does not save a profile")
        st, j = bob.post_json("/u/bob/profiles/test", dict(payload, models=["bad-model"], model="bad-model"))
        check(st == 200 and j and j.get("ok") == 0 and "401" in j.get("err", "") and "invalid api key" in j.get("err", ""),
              "connection test surfaces API error without leaking key", j)
        check("sk-chat-abcd" not in json.dumps(j or {}, ensure_ascii=False), "error text contains no API key")

        st, j = bob.post_json("/u/bob/profiles/save", payload)
        dump = json.dumps(j or {}, ensure_ascii=False)
        pid1 = (j or {}).get("id", "")
        check(st == 200 and j and j.get("ok") == 1 and pid1 and len(j.get("profiles", [])) == 1,
              "save first profile", (st, j))
        check("sk-chat-abcd" not in dump and "api_key" not in (j or {}).get("profiles", [{}])[0],
              "saved profile response masks key (no full secret)")
        p1 = (j or {}).get("profiles", [{}])[0]
        check(p1.get("is_default") is True and p1.get("key_set") is True and "abcd" in p1.get("key_hint", "")
              and p1.get("name") == "Bob 的测试模型" and p1.get("provider_name") == "自定义",
              "first profile becomes default with last-4 hint", p1)
        st, j = bob.get_json("/u/bob/profiles")
        check("sk-chat-abcd" not in json.dumps(j or {}, ensure_ascii=False), "GET profiles never returns full key")
        st, jb4 = bob.get_json("/u/bob/status")
        check(jb4 and jb4.get("chat_ready") is True and jb4.get("model") == "mock-chat"
              and jb4.get("chat_profile") == "Bob 的测试模型",
              "brain status uses saved default profile model", (jb4 or {}).get("model"))

        MockLLMHandler.calls.clear()
        st, j = bob.post_json("/u/bob/profiles/test", {
            "id": pid1, "provider": "custom", "name": "x", "api_key": "", "base_url": mock_url,
            "protocol": "chat/completions", "models": ["mock-chat"], "model": "mock-chat"})
        check(j and j.get("ok") == 1 and MockLLMHandler.calls
              and MockLLMHandler.calls[-1].get("auth") == "Bearer sk-chat-abcd",
              "testing an edited profile with blank key reuses stored key", j)
        st, j = bob.post_json("/u/bob/profiles/save", {
            "id": pid1, "provider": "custom", "name": "改名档案", "api_key": "", "base_url": mock_url,
            "protocol": "chat/completions", "models": ["mock-chat", "mock-chat-2"], "model": "mock-chat"})
        check(j and j.get("ok") == 1 and len(j.get("profiles", [])) == 1
              and j["profiles"][0].get("name") == "改名档案" and "abcd" in j["profiles"][0].get("key_hint", "")
              and j["profiles"][0].get("models") == ["mock-chat", "mock-chat-2"],
              "editing profile with blank key keeps key and updates models", (j or {}).get("profiles"))

        st, j = bob.post_json("/u/bob/profiles/save", {
            "provider": "custom", "name": "备用", "api_key": "sk-second-9999", "base_url": mock_url,
            "protocol": "chat/completions", "models": ["deepseek-chat"], "model": "deepseek-chat"})
        pid2 = (j or {}).get("id", "")
        check(j and j.get("ok") == 1 and len(j.get("profiles", [])) == 2 and j.get("default") == pid1
              and pid2 and pid2 != pid1,
              "second profile is saved without stealing default", (j or {}).get("default"))
        st, j = bob.post_json("/u/bob/profiles/save", dict(payload, protocol="responses"))
        check(j and j.get("ok") == 0 and "chat/completions" in j.get("err", ""),
              "only chat/completions protocol accepted", j)
        st, j = bob.post_json("/u/bob/profiles/default", {"id": pid2})
        check(j and j.get("ok") == 1 and j.get("default") == pid2
              and next(p for p in j["profiles"] if p["id"] == pid2).get("is_default") is True
              and next(p for p in j["profiles"] if p["id"] == pid1).get("is_default") is False,
              "switch default profile", j)
        st, jb5 = bob.get_json("/u/bob/status")
        check(jb5 and jb5.get("model") == "deepseek-chat" and jb5.get("chat_profile") == "备用",
              "brain status follows new default profile", (jb5 or {}).get("model"))
        st, j = bob.post_json("/u/bob/profiles/default", {"id": pid1})
        st, j = bob.post_json("/u/bob/profiles/delete", {"id": pid2})
        check(j and j.get("ok") == 1 and len(j.get("profiles", [])) == 1 and j.get("default") == pid1,
              "delete non-default profile leaves default intact", j)

        print("\n[4c] default profile drives brain chat while voice key stays separate")
        unit_dir = tmp / "model_unit"
        unit_dir.mkdir()
        (unit_dir / "models.json").write_text(json.dumps({
            "profiles": [{
                "id": "p_unit", "name": "单元测试档案", "provider": "custom",
                "api_key": "sk-chat-profile", "base_url": mock_url,
                "protocol": "chat/completions", "models": ["mock-chat"], "model": "mock-chat",
                "created_at": 1, "updated_at": 1,
            }],
            "default": "p_unit",
        }, ensure_ascii=False), encoding="utf-8")
        unit_env = dict(os.environ)
        for k in ("QWEN_URL", "QWEN_MODEL", "TTS_MODEL", "TTS_VOICE", "AMAP_KEY"):
            unit_env.pop(k, None)
        unit_env.update({
            "DASHSCOPE_API_KEY": "sk-voice-only-7777",
            "QIANQIAN_NO_ENVFILE": "1",
            "QIANQIAN_DATA_DIR": str(unit_dir),
            "QIANQIAN_NO_WARM": "1",
            "BRAIN_NO_BEACON": "1",
            "ASR_HEDGE_MS": "0",
            "PYTHONIOENCODING": "utf-8",
        })
        unit_code = (
            "import brain\n"
            "assert brain.API_KEY == 'sk-voice-only-7777', brain.API_KEY\n"
            "k,u,m,n,p = brain.chat_config()\n"
            "assert (k,m,n) == ('sk-chat-profile','mock-chat','单元测试档案'), (k,u,m,n)\n"
            "assert u.endswith('/chat/completions'), u\n"
            "reply = brain.qwen_reply('你好')\n"
            "assert reply == '连接成功', reply\n"
            "print('CHAT_UNIT_OK')\n"
        )
        MockLLMHandler.calls.clear()
        ru = subprocess.run([PY, "-X", "utf8", "-c", unit_code], cwd=str(SERVER), env=unit_env,
                            capture_output=True, text=True, timeout=60)
        out_u = (ru.stdout or "") + (ru.stderr or "")
        check(ru.returncode == 0 and "CHAT_UNIT_OK" in out_u,
              "brain chat_config/qwen_reply use default profile key+endpoint+model", out_u[-500:])
        check(MockLLMHandler.calls and MockLLMHandler.calls[-1].get("auth") == "Bearer sk-chat-profile"
              and (MockLLMHandler.calls[-1].get("body") or {}).get("model") == "mock-chat",
              "chat request used profile key (not voice DashScope key)", MockLLMHandler.calls[-1:] if MockLLMHandler.calls else [])

        print("\n[4d] voice DashScope key saved separately via settings endpoint")
        before_restarts = bob_log2.count("brain starting")
        st, j = bob.post_json("/u/bob/voice/key", {"DASHSCOPE_API_KEY": "sk-bob-voice-3333"})
        dump = json.dumps(j or {}, ensure_ascii=False)
        check(st == 200 and j and j.get("ok") == 1 and j.get("restarted") is True
              and "3333" in (j.get("dashscope_key") or {}).get("hint", "") and "sk-bob-voice-3333" not in dump,
              "voice key saved, masked, worker restarted", (st, j))
        st, jp = bob.get_json("/u/bob/profiles")
        check(jp and "3333" in (jp.get("dashscope_key") or {}).get("hint", "")
              and "sk-bob-voice-3333" not in json.dumps(jp, ensure_ascii=False),
              "profiles endpoint shows updated masked voice key")
        st, jb6 = bob.get_json("/u/bob/status")
        check(jb6 and jb6.get("ok") == 1 and jb6.get("model") == "mock-chat",
              "worker online with profile after voice key restart", (jb6 or {}).get("model"))
        bob_log3 = (users / "bob" / "worker.log").read_text(encoding="utf-8", errors="replace")
        check(bob_log3.count("brain starting") > before_restarts and "sk-bob-voice-3333" not in bob_log3
              and "sk-chat-abcd" not in bob_log3,
              "worker restarted for voice key and never logs secrets")
        db = sqlite3.connect(str(tmp / "accounts.db"))
        db.row_factory = sqlite3.Row
        rb = db.execute("SELECT keys_json FROM users WHERE username='bob'").fetchone()
        db.close()
        kb2 = json.loads(rb["keys_json"])
        check(kb2.get("DASHSCOPE_API_KEY") == "sk-bob-voice-3333" and kb2.get("AMAP_KEY") == "amap-bob-2222",
              "voice key update keeps AMap key untouched", kb2.keys())

        print("\n[5] device tokens + board routing")
        st, hdrs, _, _ = bob.post_form("/account/device/new", {"name": "桌面小千千"})
        check(st == 303, "bob creates device token", st)
        _, _, html_b3, _ = bob.get("/account")
        tb = tokens_from_account(html_b3)
        check(len(tb) == 1 and len(tb[0]) >= 16, "device token listed on account page", tb)
        token_b = tb[0]
        st, _, _, _ = alice.post_form("/account/device/new", {"name": "爱丽丝板"})
        _, _, html_a3, _ = alice.get("/account")
        ta = tokens_from_account(html_a3)
        check(len(ta) == 1, "alice creates device token", ta)
        token_a = ta[0]

        st, j = base.get_json("/cmd?token=bogus")
        check(st == 403 and j and j.get("ok") == 0, "unknown device token rejected (403)", (st, j))

        st, j = base.get_json("/hello?token=" + token_b)
        check(st == 200 and j and j.get("ok") == 1, "bob board hello via token", (st, j))
        _, jbs = bob.get_json("/u/bob/status")
        _, jas = alice.get_json("/u/alice/status")
        check(jbs and jbs.get("online") is True and jbs.get("board_ip") == "127.0.0.1", "bob status shows board online", jbs)
        check(jas and jas.get("online") is False, "alice not marked online by bob's board", jas)
        st, _, html_b4, _ = bob.get("/account")
        check("最近连接：刚刚" in html_b4, "device last_seen updated")

        st, j = base.get_json("/cmd")
        check(st == 200 and j and j.get("ok") == 1 and "widgets" in j, "tokenless old board falls back to owner", (st, j))
        _, jas2 = alice.get_json("/u/alice/status")
        check(jas2 and jas2.get("online") is True, "owner online via fallback routing")
        st, j = base.get_json("/hello?token=" + token_a)
        check(st == 200 and j and j.get("ok") == 1, "alice board hello via own token", (st, j))

        print("\n[6] website volume control (0-100, steps of 5, website +-10)")
        st, j = bob.post_json("/u/bob/volume", {"vol": 93})
        check(st == 200 and j and j.get("ok") == 1 and j.get("vol") == 90 and j.get("delivered") is True,
              "POST /u/bob/volume 93 -> 90 delivered", (st, j))
        st, j = bob.get_json("/u/bob/status")
        check(j and j.get("vol") == 90, "bob status reports vol 90", j)
        st, j = base.get_json("/cmd?vol=90&playing=0&sleep=0&lamp=0&token=" + token_b)
        res = (j or {}).get("result") or {}
        check(st == 200 and res.get("action") == "vol_set" and res.get("vol") == 90, "bob board receives vol_set 90", res)
        _, jas3 = alice.get_json("/u/alice/status")
        check(jas3 and jas3.get("vol") == 50, "alice volume untouched", jas3)
        st, j = bob.post_json("/u/bob/volume", {"vol": "abc"})
        check(st == 400 and j and j.get("ok") == 0, "invalid volume rejected (400)", (st, j))
        st, j = bob.post_json("/u/bob/volume", {"vol": -20})
        check(st == 200 and j and j.get("vol") == 0, "volume clamps to 0", j)
        st, j = bob.post_json("/u/bob/volume", {"vol": 150})
        check(st == 200 and j and j.get("vol") == 100, "volume clamps to 100", j)
        st, j = base.get_json("/cmd?vol=35&playing=0&sleep=0&lamp=0&token=" + token_b)
        check(st == 200, "board cmd with vol=35 ok", st)
        st, j = bob.get_json("/u/bob/status")
        check(j and j.get("vol") == 35, "board-reported vol 35 synced (keys +/-5)", j)

        print("\n[7] audio + voice stream proxying with token")
        conn = http.client.HTTPConnection(host, portal_port, timeout=30)
        conn.request("GET", "/audio/tts_test.wav")
        r = conn.getresponse()
        data = r.read()
        conn.close()
        check(r.status == 200 and data.startswith(b"RIFF") and len(data) == 124, "owner-fallback audio bytes served", (r.status, len(data)))
        conn = http.client.HTTPConnection(host, portal_port, timeout=30)
        conn.request("GET", "/audio/tts_test.wav?token=" + token_b)
        r = conn.getresponse()
        data_b = r.read()
        conn.close()
        check(r.status == 404, "bob token cannot read alice's cache file (404)", r.status)
        conn = http.client.HTTPConnection(host, portal_port, timeout=30)
        conn.request("GET", "/audio/tts_test.wav?token=" + token_a)
        r = conn.getresponse()
        data_a = r.read()
        conn.close()
        check(r.status == 200 and len(data_a) == 124, "alice token reads own cache file", r.status)

        st, body = chunked_post(host, portal_port, "/voice/stream?token=" + token_b,
                                [b"\0" * 400, b"\0" * 400], {"Content-Type": "audio/pcm"})
        try:
            jv = json.loads(body)
        except Exception:
            jv = {}
        check(st == 200 and jv.get("ok") == 0 and jv.get("err") == "empty stream",
              "chunked /voice/stream proxied to token owner's worker", (st, body[:120]))

        print("\n[8] login / logout / validation")
        anon = Browser(host, portal_port)
        st, _, html_bad, _ = anon.post_form("/login", {"username": "alice", "password": "wrong-pw"})
        check(st == 200 and "用户名或密码不对" in html_bad, "wrong password rejected", st)
        st, hdrs, _, sc = anon.post_form("/login", {"username": "alice", "password": "secret123"})
        check(st == 303 and hdrs.get("location") == "/u/alice/", "login redirects to own site", (st, hdrs.get("location")))
        st, j = anon.get_json("/u/alice/status")
        check(st == 200, "logged in cookie works on workspace", st)
        st, hdrs, _, _ = anon.get("/logout")
        check(st == 303 and hdrs.get("location") == "/", "logout redirects home", st)
        st, j = anon.get_json("/u/alice/status")
        check(st == 401, "session invalid after logout", st)
        st, _, html_dup, _ = Browser(host, portal_port).post_form("/register", {
            "username": "alice", "password": "secret123", "password2": "secret123"})
        check(st == 200 and "已经被注册" in html_dup, "duplicate username rejected")
        st, _, html_badu, _ = Browser(host, portal_port).post_form("/register", {
            "username": "A!", "password": "secret123", "password2": "secret123"})
        check(st == 200 and "用户名需为" in html_badu, "bad username rejected")
        st, _, html_badp, _ = Browser(host, portal_port).post_form("/register", {
            "username": "charlie", "password": "123", "password2": "123"})
        check(st == 200 and "密码至少 6 位" in html_badp, "short password rejected")
        st, _, html_kept, _ = Browser(host, portal_port).post_form("/register", {
            "username": "charlie", "password": "123", "password2": "123", "display_name": "查理"})
        check('value="charlie"' in html_kept and 'value="查理"' in html_kept,
              "failed registration keeps username/display_name for retry")

        print("\n[8b] Chinese username + Chinese/English nickname")
        zh = Browser(host, portal_port)
        st, hdrs, _, sc = zh.post_form("/register", {
            "username": "小千千", "password": "secret789", "password2": "secret789",
            "display_name": "小千千 AI"})
        zh_enc = quote("小千千", safe="")
        check(st == 303 and hdrs.get("location") == "/u/%s/" % zh_enc,
              "Chinese username registers and redirects to encoded main page", (st, hdrs.get("location")))
        st, _, acct_zh, _ = zh.get("/account")
        check(('href="/u/%s/"' % zh_enc) in acct_zh and "小千千 AI" in acct_zh,
              "Chinese username account page percent-encodes console URL, keeps mixed nickname")
        st, _, panel_zh, _ = zh.get("/u/%s/" % zh_enc)
        check(st == 200 and "小千千" in panel_zh, "Chinese username workspace proxies to its worker", st)
        zh_login = Browser(host, portal_port)
        st, hdrs, _, sc = zh_login.post_form("/login", {
            "username": "小千千", "password": "secret789"})
        check(st == 303 and hdrs.get("location") == "/u/%s/" % zh_enc,
              "Chinese username login redirects to encoded workspace", (st, hdrs.get("location")))
        st, j = zh_login.get_json("/u/%s/status" % zh_enc)
        check(st == 200 and j and j.get("ok") == 1,
              "Chinese username cookie works on workspace status", (st, j))

        print("\n[9] device revoke")
        st, hdrs, _, _ = bob.post_form("/account/device/revoke", {"token": token_b})
        check(st == 303, "revoke device token", st)
        st, j = base.get_json("/cmd?token=" + token_b)
        check(st == 403, "revoked token rejected", st)
        st, j = base.get_json("/cmd?token=" + token_a)
        check(st == 200 and j and j.get("ok") == 1, "other user's token unaffected", st)
    finally:
        try:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except Exception:
                proc.kill()
        except Exception:
            pass
        for pf in list(users.glob("*/worker.pid")):
            kill_pid_file(pf)
        time.sleep(0.5)
        for pf in list(users.glob("*/worker.pid")):
            kill_pid_file(pf)
        logf.close()
        try:
            mock_srv.shutdown()
            mock_srv.server_close()
        except Exception:
            pass
        if FAILS:
            print("\n--- portal.log tail ---")
            print(tail_log())
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + ("=" * 50))
    if FAILS:
        print("FAILED %d checks:" % len(FAILS))
        for f in FAILS:
            print("  -", f)
        raise SystemExit(1)
    print("ALL PORTAL CHECKS PASSED")


if __name__ == "__main__":
    main()
