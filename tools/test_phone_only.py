# -*- coding: utf-8 -*-
"""Phone-only scenario check: full test portal + brain with no PC data, no ffmpeg, no local ASR deps.

Simulates a fresh phone-hosted install: empty legacy dir (no .env / no data), isolated accounts/users,
PATH with no ffmpeg, ASR_HEDGE_MS=0, portal bound to 0.0.0.0, new account + fake Key via website,
board-style HTTP polling, website control push, and ffmpeg-free TTS/song conversion.

    tools/.venv/Scripts/python.exe tools/test_phone_only.py
"""
import hashlib
import http.client
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "server"
PY = sys.executable

FAILS = []

LAMP_LINES = [
    "哼，灯开好了，用户。可别指望本小姐每次都这么听话。",
    "灯亮啦，看在你求我的份上。",
    "开好了开好了，哼，这点小事也来麻烦本小姐。",
    "灯已经亮了，用户，满意了吧？",
    "本小姐出马，灯当然一下就亮啦。",
    "真是的，灯给你开好了，下次自己动手嘛。",
]


def check(cond, label, extra=""):
    print(("  ok   " if cond else "  FAIL ") + label + ((" :: " + str(extra)) if (extra and not cond) else ""))
    if not cond:
        FAILS.append(label)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def free_port_base():
    for base in range(9000, 9800, 20):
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
        st, _, body, _ = self.get(path)
        try:
            return st, json.loads(body)
        except Exception:
            return st, None

    def post_form(self, path, fields):
        return self.req("POST", path, urlencode(fields),
                        headers={"Content-Type": "application/x-www-form-urlencoded"})

    def post_json(self, path, obj):
        st, _, body, _ = self.req("POST", path, json.dumps(obj).encode("utf-8"),
                                  headers={"Content-Type": "application/json"})
        try:
            return st, json.loads(body)
        except Exception:
            return st, None


def kill_pid_file(p):
    try:
        pid = int(Path(p).read_text().strip())
    except Exception:
        return
    try:
        os.kill(pid, 9)
    except Exception:
        pass


def write_wav16(path, rate=16000, frames=1600):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x01\x00" * frames)


def test_hotspot_ip_fallback():
    print("\n[1] hotspot IP detection without a default route")
    sys.path.insert(0, str(SERVER))
    import netutil
    orig_sock, orig_run, orig_which = netutil.socket.socket, netutil.subprocess.run, netutil.shutil.which

    class FakeSock:
        def __init__(self, *a, **k):
            pass

        def connect(self, *a):
            raise OSError("no route to host")

        def close(self):
            pass

    class R:
        stdout = "2: rmnet0 inet 10.20.30.40/24\n3: wlan0 inet 192.168.43.1/24\n"

    try:
        netutil.socket.socket = lambda *a, **k: FakeSock()
        netutil.shutil.which = lambda name: "/system/bin/" + name if name == "ip" else None
        netutil.subprocess.run = lambda *a, **k: R()
        ip = netutil.local_ip()
        check(ip == "192.168.43.1", "prefers 192.168.x hotspot IP over 10.x carrier IP", ip)
    finally:
        netutil.socket.socket, netutil.subprocess.run, netutil.shutil.which = orig_sock, orig_run, orig_which
    check(netutil.local_ip() != "127.0.0.1", "local_ip finds this machine LAN IP", netutil.local_ip())


def test_ffmpeg_free_audio(tmp, emptybin):
    print("\n[2] ffmpeg-free TTS + song conversion (phone unit)")
    unit_tmp = tmp / "unit"
    unit_tmp.mkdir()
    env = dict(os.environ)
    for k in ("DASHSCOPE_API_KEY", "AMAP_KEY", "QWEN_URL", "QWEN_MODEL",
              "TTS_MODEL", "TTS_VOICE", "ASR_MODE", "ASR_HEDGE_MS",
              "QIANQIAN_DATA_DIR", "QIANQIAN_NO_ENVFILE", "QIANQIAN_NO_WARM"):
        env.pop(k, None)
    env.update({
        "PATH": str(emptybin),
        "QIANQIAN_NO_ENVFILE": "1",
        "QIANQIAN_DATA_DIR": str(unit_tmp / "data"),
        "QIANQIAN_NO_WARM": "1",
        "BRAIN_NO_BEACON": "1",
        "ASR_HEDGE_MS": "0",
        "PYTHONIOENCODING": "utf-8",
        "UNIT_TMP": str(unit_tmp),
    })
    code = r"""
import os, sys, wave, struct
from pathlib import Path
tmp = Path(os.environ["UNIT_TMP"])
import brain
assert brain.shutil.which("ffmpeg") is None, "ffmpeg should be hidden"
pcm = b"".join(struct.pack("<h", (i % 200) - 100) for i in range(2400))
fmt = struct.pack("<4sIHHIIHH", b"fmt ", 16, 1, 1, 24000, 48000, 2, 16)
src = tmp / "raw.src"
src.write_bytes(b"RIFF" + struct.pack("<I", 0x7FFFFFFF) + b"WAVE" + fmt
                + struct.pack("<4sI", b"data", 0x7FFFFFFF) + pcm)
out = tmp / "tts_test.wav"
brain._tts_convert_pure(src, out)
with wave.open(str(out), "rb") as w:
    assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (16000, 1, 2)
    frames = w.getnframes()
assert abs(frames - (1600 + 6400)) <= 2, frames
good = tmp / "song16k.wav"
with wave.open(str(good), "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(b"\0\0" * 1600)
name = brain.song_wav(good)
assert name.startswith("song_") and (brain.CACHE / name).stat().st_size > 44
bad = tmp / "song8k.wav"
with wave.open(str(bad), "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b"\0\0" * 800)
try:
    brain.song_wav(bad)
    raise AssertionError("expected RuntimeError for 8k wav without ffmpeg")
except RuntimeError as e:
    assert "ffmpeg" in str(e)
print("PHONE_UNIT_OK", frames, name)
"""
    r = subprocess.run([PY, "-X", "utf8", "-c", code], cwd=str(SERVER), env=env,
                       capture_output=True, text=True, timeout=60)
    out = (r.stdout or "") + (r.stderr or "")
    check(r.returncode == 0 and "PHONE_UNIT_OK" in out,
          "TTS pure resample (24k->16k + 0.4s pad) and 16k WAV song copy without ffmpeg", out[-600:])


def main():
    tmp = Path(tempfile.mkdtemp(prefix="qq_phone_"))
    emptybin = tmp / "nobin"
    emptybin.mkdir()
    legacy = tmp / "legacy_empty"
    (legacy / "cache").mkdir(parents=True)
    users = tmp / "users"
    users.mkdir(parents=True)
    for line in LAMP_LINES:
        key = hashlib.md5(("qwen3-tts-flash|Cherry|p400|" + line).encode("utf-8")).hexdigest()[:16]
        (legacy / "cache" / ("tts_%s.wav" % key)).write_bytes(b"RIFF" + b"\0" * 400)

    test_hotspot_ip_fallback()
    test_ffmpeg_free_audio(tmp, emptybin)

    portal_port = free_port()
    wbase = free_port_base()
    env = dict(os.environ)
    for k in ("DASHSCOPE_API_KEY", "AMAP_KEY", "QWEN_URL", "QWEN_MODEL", "TTS_MODEL",
              "TTS_VOICE", "ASR_MODE", "ASR_HEDGE_MS", "QIANQIAN_DATA_DIR",
              "QIANQIAN_NO_ENVFILE", "QIANQIAN_NO_WARM", "BRAIN_HOST", "BRAIN_PORT"):
        env.pop(k, None)
    env.update({
        "PATH": str(emptybin),                 # phone without ffmpeg / external tools
        "PORTAL_PORT": str(portal_port),
        "PORTAL_HOST": "0.0.0.0",
        "PORTAL_NO_BEACON": "1",
        "PORTAL_WORKER_PORT_BASE": str(wbase),
        "PORTAL_WORKER_TIMEOUT": "40",
        "QIANQIAN_ACCOUNTS_DB": str(tmp / "accounts.db"),
        "QIANQIAN_USERS_DIR": str(users),
        "QIANQIAN_LEGACY_DIR": str(legacy),
        "QIANQIAN_NO_ENVFILE": "1",
        "QIANQIAN_NO_WARM": "1",
        "ASR_HEDGE_MS": "0",
        "PYTHONUNBUFFERED": "1",
        "PYTHONIOENCODING": "utf-8",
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
        print("\n[3] fresh phone portal + owner account + fake Key")
        host = "127.0.0.1"
        base = Browser(host, portal_port)
        up = False
        for _ in range(120):
            if proc.poll() is not None:
                break
            try:
                st, _, body, _ = base.get("/")
                if st == 200 and "测试型官网" in body:
                    up = True
                    break
            except Exception:
                time.sleep(0.25)
        check(up, "portal starts from empty phone data (no .env, no PC data)", tail_log())
        if not up:
            return

        import netutil
        lan = netutil.local_ip()
        if lan != "127.0.0.1":
            lb = Browser(lan, portal_port)
            st, _, body, _ = lb.get("/")
            check(st == 200 and "测试型官网" in body and lan in body,
                  "website reachable on 0.0.0.0 via LAN IP %s" % lan, st)
        else:
            print("  skip LAN IP reachability (no LAN address found)")

        phone = Browser(host, portal_port)
        st, hdrs, html_reg, sc = phone.post_form("/register", {
            "username": "phoneuser", "password": "phone123", "password2": "phone123",
            "display_name": "手机新人"})
        check(st == 303 and hdrs.get("location") == "/u/phoneuser/",
              "new phone account registers and lands on main chat page", (st, hdrs.get("location")))
        st, _, acct, _ = phone.get("/account")
        check("主人" in acct and "尾号" not in acct, "fresh phone owner starts without inherited keys")
        st, hdrs, _, _ = phone.post_form("/account/keys", {
            "DASHSCOPE_API_KEY": "sk-phone-dummy-0000",
            "AMAP_KEY": "", "QWEN_URL": "", "QWEN_MODEL": "", "TTS_MODEL": ""})
        check(st == 303 and "msg=" in hdrs.get("location", ""), "phone browser saves DashScope Key", st)
        st, _, acct2, _ = phone.get("/account")
        check("尾号 0000" in acct2 and "sk-phone-dummy-0000" not in acct2,
              "saved key is masked, never rendered back")

        st, j = (0, None)
        for _ in range(120):
            st, j = phone.get_json("/u/phoneuser/status")
            if st == 200 and j and j.get("ok") == 1:
                break
            time.sleep(0.25)
        check(st == 200 and j and j.get("ok") == 1, "owner brain worker runs on phone install", (st, j))
        if not (st == 200 and j and j.get("ok") == 1):
            return
        worker_log = (users / "phoneuser" / "worker.log").read_text(encoding="utf-8", errors="replace")
        check("key: loaded" in worker_log, "worker loaded Key from phone account db")
        check("sk-phone-dummy-0000" not in worker_log, "worker log never contains the key")

        print("\n[4] board protocol without device token (owner fallback)")
        st, j = base.get_json("/hello")
        check(st == 200 and j and j.get("ok") == 1, "board hello via phone portal", (st, j))
        st, j = base.get_json("/cmd?vol=50&sleep=0&lamp=0&playing=0")
        check(st == 200 and j and j.get("ok") == 1 and "widgets" in j, "board /cmd polling works", (st, j))
        st, j = phone.post_json("/u/phoneuser/volume", {"vol": 70})
        check(st == 200 and j and j.get("ok") == 1 and j.get("vol") == 70 and j.get("delivered") is True,
              "website volume push queued for board", (st, j))
        st, j = base.get_json("/cmd?vol=70&sleep=0&lamp=0&playing=0")
        res = (j or {}).get("result") or {}
        check(res.get("action") == "vol_set" and res.get("vol") == 70 and res.get("ok") == 1,
              "board receives vol_set 70 with ok=1", res)

        print("\n[5] website control -> brain routing -> board outbox (cached TTS, no network)")
        st, j = phone.post_json("/u/phoneuser/web/send", {"text": "开灯"})
        check(st == 200 and j and j.get("action") == "lamp_on" and j.get("reply") in LAMP_LINES
              and j.get("audios") and j.get("delivered") is True,
              "phone website lamp_on command -> reply + audio + delivered", (st, j))
        st, j = base.get_json("/cmd?vol=70&sleep=0&lamp=1&playing=0")
        res = (j or {}).get("result") or {}
        check(res.get("action") == "lamp_on" and res.get("audios") and res.get("ok") == 1,
              "board outbox carries lamp_on action + audio URL", res)
        st, _, spa, _ = phone.get("/u/phoneuser/")
        check(st == 200 and "小千千" in spa and "app.js" in spa, "phone browser gets user control panel SPA", st)
        st, _, js, _ = phone.get("/u/phoneuser/app.js")
        check(st == 200 and "volLabel" in js, "phone browser gets app.js via portal proxy", st)
        st, j = phone.get_json("/u/phoneuser/status")
        check(j and j.get("online") is True and j.get("vol") == 70,
              "phone status shows board online + vol 70", j)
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
        time.sleep(0.4)
        for pf in list(users.glob("*/worker.pid")):
            kill_pid_file(pf)
        logf.close()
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
    print("ALL PHONE-ONLY SERVER CHECKS PASSED")


if __name__ == "__main__":
    main()
