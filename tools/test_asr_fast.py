# -*- coding: utf-8 -*-
"""B3 local ASR acceleration: hedge/fallback unit tests + real GPU benchmark."""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
import requests
import brain

SAMPLES = Path(__file__).resolve().parent / "asr_samples"
fails = []


def check(name, cond, detail=""):
    if cond:
        print("PASS", name, detail)
    else:
        fails.append(name)
        print("FAIL", name, detail)


ORIG = dict(mode=brain.ASR_MODE, hedge=brain.ASR_HEDGE_MS, key=brain.API_KEY,
            whisper=brain._whisper, dev=brain._asr_device)
real_cloud, real_local = brain.transcribe_cloud, brain.transcribe_local


def setup_hedge(hedge_ms=400):
    brain._whisper = object()
    brain._asr_device = "cuda"
    brain._asr_hedge_broken = False
    brain.ASR_MODE = "cloud"
    brain.API_KEY = "test-key"
    brain.ASR_HEDGE_MS = hedge_ms


def restore():
    brain.transcribe_cloud, brain.transcribe_local = real_cloud, real_local
    brain.ASR_MODE, brain.ASR_HEDGE_MS, brain.API_KEY = ORIG["mode"], ORIG["hedge"], ORIG["key"]
    brain._whisper, brain._asr_device = None, ""
    brain._asr_force_cpu = False
    brain._asr_hedge_broken = False


def cloud_fast(path):
    time.sleep(0.05)
    return "明天天气怎么样"


def local_slow(path):
    time.sleep(0.5)
    return "本地结果"


# 1. cloud answers before hedge -> cloud wins
setup_hedge(400)
brain.transcribe_cloud, brain.transcribe_local = cloud_fast, local_slow
timing = {}
t0 = time.time()
out = brain.transcribe_wav("x.wav", timing)
dt = time.time() - t0
check("cloud fast wins", out == "明天天气怎么样" and timing.get("asr_src") == "cloud" and dt < 0.35,
      (out, timing.get("asr_src"), round(dt, 3)))

# 2. local finishes first but cloud still within hedge -> cloud still wins
setup_hedge(500)


def cloud_mid(path):
    time.sleep(0.3)
    return "云结果"


def local_quick(path):
    time.sleep(0.08)
    return "本地结果"


brain.transcribe_cloud, brain.transcribe_local = cloud_mid, local_quick
timing = {}
out = brain.transcribe_wav("x.wav", timing)
check("cloud inside hedge beats earlier local", out == "云结果" and timing.get("asr_src") == "cloud",
      (out, timing.get("asr_src")))

# 3. cloud slower than hedge -> local_fast at hedge deadline, not waiting cloud
setup_hedge(250)


def cloud_slow(path):
    time.sleep(1.5)
    return "迟到的云"


def local_ok(path):
    time.sleep(0.08)
    return "本地结果"


brain.transcribe_cloud, brain.transcribe_local = cloud_slow, local_ok
timing = {}
t0 = time.time()
out = brain.transcribe_wav("x.wav", timing)
dt = time.time() - t0
check("local_fast after hedge deadline", out == "本地结果" and timing.get("asr_src") == "local_fast"
      and 0.22 <= dt < 0.6 and timing.get("asr_dev") == "cuda",
      (out, timing, round(dt, 3)))

# 4. cloud connection error -> local_fallback immediately (no 0.4s retry delay)
setup_hedge(400)


def cloud_down(path):
    raise requests.exceptions.ConnectionError("network down")


brain.transcribe_cloud, brain.transcribe_local = cloud_down, local_ok
timing = {}
t0 = time.time()
out = brain.transcribe_wav("x.wav", timing)
dt = time.time() - t0
check("cloud down -> local_fallback fast", out == "本地结果" and timing.get("asr_src") == "local_fallback"
      and dt < 0.3, (out, timing, round(dt, 3)))

# 5. cloud down and local hears nothing -> empty local_fallback
setup_hedge(400)
brain.transcribe_cloud = cloud_down
brain.transcribe_local = lambda path: ""
timing = {}
out = brain.transcribe_wav("x.wav", timing)
check("cloud down + local empty", out == "" and timing.get("asr_src") == "local_fallback", (out, timing))

# 6. local error while cloud fine -> cloud wins, hedge disabled afterwards
setup_hedge(400)


def local_boom(path):
    raise RuntimeError("cublas boom")


brain.transcribe_cloud, brain.transcribe_local = cloud_mid, local_boom
timing = {}
out = brain.transcribe_wav("x.wav", timing)
check("local error -> cloud + hedge disabled", out == "云结果" and timing.get("asr_src") == "cloud"
      and brain._asr_hedge_broken and not brain._can_hedge(), (out, timing.get("asr_src"), brain._asr_hedge_broken))

# 7. local slower than hedge, cloud hung -> returns local as soon as it finishes
setup_hedge(120)
brain.transcribe_cloud = cloud_slow


def local_slower(path):
    time.sleep(0.3)
    return "慢一点本地"


brain.transcribe_local = local_slower
timing = {}
t0 = time.time()
out = brain.transcribe_wav("x.wav", timing)
dt = time.time() - t0
check("local finishes after deadline -> local_fast", out == "慢一点本地" and timing.get("asr_src") == "local_fast"
      and dt < 0.55, (out, timing, round(dt, 3)))

# 8. both fail while hedged -> legacy fallback re-raises local error
setup_hedge(300)


def cloud_reject(path):
    raise ValueError("bad request")


brain.transcribe_cloud = cloud_reject
brain.transcribe_local = local_boom
raised = False
try:
    brain.transcribe_wav("x.wav", {})
except Exception:
    raised = True
check("both fail propagates", raised and brain._asr_hedge_broken)

# 9. hedge disabled -> old cloud-first path (retry on ConnectionError then local)
setup_hedge(0)
brain.transcribe_cloud = cloud_down
brain.transcribe_local = local_ok
timing = {}
t0 = time.time()
out = brain.transcribe_wav("x.wav", timing)
dt = time.time() - t0
check("no hedge legacy fallback", out == "本地结果" and timing.get("asr_src") == "local" and dt >= 0.38,
      (out, timing.get("asr_src"), round(dt, 3)))

restore()

# ---- 10. real GPU benchmark on clean samples ----
if not os.environ.get("ASR_SKIP_REAL"):
    t0 = time.time()
    brain.get_whisper()
    load_s = time.time() - t0
    check("real local model on cuda", brain._asr_device == "cuda", "device=%s load=%.1fs" % (brain._asr_device, load_s))
    # warmup once
    brain.transcribe_local(str(SAMPLES / "weather.wav"))
    for name in ("weather", "memory", "song"):
        p = str(SAMPLES / (name + ".wav"))
        times = []
        txt = ""
        for _ in range(2):
            t0 = time.time()
            txt = brain.transcribe_local(p)
            times.append(round(time.time() - t0, 3))
        check("local transcribe %s" % name, bool(txt) and times[-1] < 2.5,
              "%.3fs -> %r" % (times[-1], txt))
    # real transcribe_wav with live cloud vs local hedge
    if brain.API_KEY:
        for name in ("weather", "memory", "song"):
            p = str(SAMPLES / (name + ".wav"))
            timing = {}
            t0 = time.time()
            try:
                out = brain.transcribe_wav(p, timing)
                dt = round(time.time() - t0, 3)
                check("live transcribe_wav %s" % name, bool(out),
                      "%ss src=%s asr=%sms -> %r" % (dt, timing.get("asr_src"), timing.get("asr"), out))
            except Exception as e:
                check("live transcribe_wav %s" % name, False, repr(e))

print("\n%s (%d failed)" % ("ALL PASSED" if not fails else "FAILED", len(fails)))
sys.exit(1 if fails else 0)
