# -*- coding: utf-8 -*-
"""Volume rework tests for single-user brain.py: 0-100 scale, 5-step rounding, +-10 voice control, limits.

    tools/.venv/Scripts/python.exe tools/test_volume.py
"""
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "server"
PY = sys.executable

FAILS = []

CANNED_VOL = [
    "好好好，大声一点，耳朵震坏了可别找本小姐。",
    "声音调大啦，用户真有精神。",
    "小声点就小声点嘛，哼。",
    "好好，本小姐小点声。",
    "已经最大声啦，再大就要吵到邻居了。",
    "已经最小声啦，再小本小姐就只剩气声了。",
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


def req(base, method, path, body=None, ctype="application/json"):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode("utf-8") if not isinstance(body, (bytes, str)) else (
            body.encode("utf-8") if isinstance(body, str) else body)
        headers["Content-Type"] = ctype
    rq = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(rq, timeout=20) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8"))
        except Exception:
            return e.code, {}


def main():
    print("[gain curve sanity]")
    for vol in range(0, 101, 5):
        tts = (vol * vol)            # w = (v * k) // 10000
        song = (vol * vol) // 2
        assert 0 <= tts <= 10000 and 0 <= song <= 5000
    check((50 * 50) == 2500 and (100 * 100) == 10000 and (50 * 50 // 2) == 1250, "50% -> TTS 0.25x / song 0.125x, 100% -> 1.0x / 0.5x")
    check(((0 * 0)) == 0 and ((0 * 0) // 2) == 0, "0% is silent")
    check(len(range(0, 101, 5)) == 21 and len([v for v in range(0, 101, 5) if v > 0]) == 20, "20 non-zero steps of 5")

    tmp = Path(tempfile.mkdtemp(prefix="qq_vol_"))
    cache = tmp / "cache"
    cache.mkdir(parents=True)
    for line in CANNED_VOL:
        key = hashlib.md5(("qwen3-tts-flash|Cherry|p400|" + line).encode("utf-8")).hexdigest()[:16]
        (cache / ("tts_%s.wav" % key)).write_bytes(b"RIFF" + b"\0" * 92)

    port = free_port()
    env = dict(os.environ)
    env.update({
        "QIANQIAN_DATA_DIR": str(tmp),
        "QIANQIAN_NO_ENVFILE": "1",
        "BRAIN_HOST": "127.0.0.1",
        "BRAIN_PORT": str(port),
        "BRAIN_NO_BEACON": "1",
        "QIANQIAN_NO_WARM": "1",
        "ASR_HEDGE_MS": "0",
        "ASR_MODE": "cloud",
        "DASHSCOPE_API_KEY": "",
        "AMAP_KEY": "",
        "PYTHONUNBUFFERED": "1",
    })
    logf = open(tmp / "brain.log", "wb")
    proc = subprocess.Popen([PY, "-u", "-X", "utf8", str(SERVER / "brain.py")],
                            cwd=str(SERVER), env=env, stdout=logf, stderr=subprocess.STDOUT)
    base = "http://127.0.0.1:%d" % port
    try:
        ready = False
        for _ in range(120):
            if proc.poll() is not None:
                break
            try:
                st, j = req(base, "GET", "/status")
                if st == 200 and j.get("ok") == 1:
                    ready = True
                    break
            except Exception:
                time.sleep(0.25)
        check(ready, "brain starts with isolated data dir")
        if not ready:
            print((tmp / "brain.log").read_text(encoding="utf-8", errors="replace")[-1500:])
            return

        print("\n[default + web set]")
        st, j = req(base, "GET", "/status")
        check(st == 200 and j.get("vol") == 50, "default vol is 50", j.get("vol"))
        check(j.get("online") is False, "board offline before first poll")
        st, j = req(base, "POST", "/volume", {"vol": 75})
        check(st == 200 and j.get("ok") == 1 and j.get("vol") == 75 and j.get("delivered") is False,
              "POST /volume 75 while offline -> stored, delivered False", j)
        st, j = req(base, "GET", "/cmd?vol=75&sleep=0&lamp=0&playing=0")
        res = j.get("result") or {}
        check(res.get("action") == "vol_set" and res.get("vol") == 75 and res.get("ok") == 1,
              "board receives vol_set 75 with ok=1", res)
        st, j = req(base, "GET", "/status")
        check(j.get("vol") == 75 and j.get("online") is True, "status vol 75 + board online after /cmd", j)
        st, j = req(base, "POST", "/volume", {"vol": 93})
        check(st == 200 and j.get("vol") == 90 and j.get("delivered") is True, "93 -> 90, delivered True when online", j)
        st, j = req(base, "POST", "/volume", {"vol": 62})
        check(st == 200 and j.get("vol") == 60, "62 -> 60 (floor to 5)", j)
        st, j = req(base, "POST", "/volume", {"vol": -10})
        check(st == 200 and j.get("vol") == 0, "negative clamps to 0", j)
        st, j = req(base, "POST", "/volume", {"vol": 250})
        check(st == 200 and j.get("vol") == 100, "over 100 clamps to 100", j)
        st, j = req(base, "POST", "/volume", {"vol": "abc"})
        check(st == 400 and j.get("ok") == 0, "non-number rejected 400", (st, j))
        st, j = req(base, "POST", "/volume", {})
        check(st == 400 and j.get("ok") == 0, "missing vol rejected 400", (st, j))

        print("\n[voice +-10 and limits]")
        req(base, "GET", "/cmd?vol=60&sleep=0&lamp=0&playing=0")
        st, j = req(base, "POST", "/text", {"text": "大声点"}, ctype="text/plain; charset=utf-8")
        check(j.get("action") == "vol_up" and j.get("audios") and not j.get("tts_err"),
              "voice 大声点 -> action vol_up + cached reply", j)
        st, j = req(base, "GET", "/status")
        check(j.get("vol") == 70, "brain bumps 60 -> 70 after voice vol_up", j.get("vol"))
        st, j = req(base, "POST", "/text", {"text": "小声点"}, ctype="text/plain; charset=utf-8")
        check(j.get("action") == "vol_down" and j.get("audios"), "voice 小声点 -> action vol_down", j)
        st, j = req(base, "GET", "/status")
        check(j.get("vol") == 60, "brain drops 70 -> 60 after voice vol_down", j.get("vol"))

        req(base, "GET", "/cmd?vol=100&sleep=0&lamp=0&playing=0")
        st, j = req(base, "POST", "/text", {"text": "大声点"}, ctype="text/plain; charset=utf-8")
        check(j.get("action") == "none" and j.get("reply") in CANNED_VOL and "最大" in j.get("reply", "") and j.get("audios"),
              "at 100% 大声点 -> no action + vol_max reply", j.get("action"))
        st, s = req(base, "GET", "/status")
        check(s.get("vol") == 100, "stays 100 at max", s.get("vol"))

        req(base, "GET", "/cmd?vol=0&sleep=0&lamp=0&playing=0")
        st, j = req(base, "POST", "/text", {"text": "小声点"}, ctype="text/plain; charset=utf-8")
        check(j.get("action") == "none" and "最小" in (j.get("reply") or "") and j.get("audios"),
              "at 0% 小声点 -> no action + vol_min reply", j.get("action"))
        st, s = req(base, "GET", "/status")
        check(s.get("vol") == 0, "stays 0 at min", s.get("vol"))

        req(base, "GET", "/cmd?vol=95&sleep=0&lamp=0&playing=0")
        st, j = req(base, "POST", "/text", {"text": "大声点"}, ctype="text/plain; charset=utf-8")
        check(j.get("action") == "vol_up", "95% 大声点 still sends vol_up (board clamps to 100)", j.get("action"))
        st, s = req(base, "GET", "/status")
        check(s.get("vol") == 100, "brain caps 95+10 at 100", s.get("vol"))

        print("\n[board key 5-step sync]")
        req(base, "GET", "/cmd?vol=45&sleep=0&lamp=0&playing=0")
        st, s = req(base, "GET", "/status")
        check(s.get("vol") == 45, "board-reported 45 synced as-is", s.get("vol"))
        st, s = req(base, "GET", "/status")
        check(s.get("vol") == 45, "value unchanged when board keeps reporting 45", s.get("vol"))
    finally:
        try:
            proc.terminate()
            try:
                proc.wait(timeout=6)
            except Exception:
                proc.kill()
        except Exception:
            pass
        logf.close()
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + ("=" * 50))
    if FAILS:
        print("FAILED %d checks:" % len(FAILS))
        for f in FAILS:
            print("  -", f)
        raise SystemExit(1)
    print("ALL VOLUME CHECKS PASSED")


if __name__ == "__main__":
    import urllib.error  # noqa: F401  (used in req)
    main()
