# -*- coding: utf-8 -*-
"""Live test for POST /voice/stream (chunked raw PCM) on the local brain."""
import array
import json
import math
import socket
import sys
import time
import wave
from pathlib import Path

HOST, PORT = "127.0.0.1", 8000
SAMPLES = Path(__file__).resolve().parent / "asr_samples"


def load_pcm(name):
    with wave.open(str(SAMPLES / name), "rb") as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1 and w.getsampwidth() == 2
        raw = w.readframes(w.getnframes())
    # trim the sample's own trailing silence so we control the tail like the board does
    a = array.array("h")
    a.frombytes(raw)
    end = len(a)
    while end >= 400:
        seg = a[end - 400:end]
        if math.sqrt(sum(x * x for x in seg) / 400.0) < 300:
            end -= 400
        else:
            break
    return raw[:end * 2]


def stream_post(pcm, query="", pace_ms=25, chunk=800):
    s = socket.create_connection((HOST, PORT), timeout=10)
    head = ("POST /voice/stream%s HTTP/1.1\r\nHost: %s\r\nContent-Type: audio/pcm\r\n"
            "Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n" % (query, HOST)).encode()
    s.sendall(head)
    t0 = time.time()
    for i in range(0, len(pcm), chunk):
        part = pcm[i:i + chunk]
        s.sendall(("%x\r\n" % len(part)).encode() + part + b"\r\n")
        if pace_ms:
            time.sleep(pace_ms / 1000.0)
    t_sent = time.time()
    s.sendall(b"0\r\n\r\n")
    s.settimeout(30)
    data = b""
    while True:
        try:
            c = s.recv(4096)
        except socket.timeout:
            break
        if not c:
            break
        data += c
    t_resp = time.time()
    s.close()
    head, _, body = data.partition(b"\r\n\r\n")
    return json.loads(body), t_sent - t0, t_resp - t_sent


def main():
    weather = load_pcm("weather.wav")
    silence = b"\x00" * 8000      # 250 ms, like the board's quiet tail (10 blocks)
    print("weather pcm bytes", len(weather), "dur %.2fs" % (len(weather) / 32000.0))

    r, ts, tr = stream_post(weather + silence)
    print("A normal+silence-tail: ok=%s kind=%s text=%r action=%s early=%s timing=%s (send %.2fs resp %.2fs)"
          % (r.get("ok"), r.get("kind"), r.get("text"), r.get("action"),
             r.get("timing", {}).get("early"), r.get("timing"), ts, tr))
    assert r.get("ok") == 1 and r.get("timing", {}).get("early") == 1

    r, ts, tr = stream_post(weather, pace_ms=0)
    print("B fast no-tail: ok=%s kind=%s text=%r early=%s timing=%s"
          % (r.get("ok"), r.get("kind"), r.get("text"), r.get("timing", {}).get("early"),
             r.get("timing")))
    assert r.get("ok") == 1 and not r.get("timing", {}).get("early")

    # speech -> 150ms pause (triggers early) -> speech again, ends with no quiet:
    # the stale early snapshot must be dropped and a fresh ASR used.
    pause = b"\x00" * 4800        # 150 ms
    r, ts, tr = stream_post(weather + pause + weather)
    tmg = r.get("timing", {})
    print("C pause-then-resume: ok=%s kind=%s text=%r early=%s timing=%s"
          % (r.get("ok"), r.get("kind"), r.get("text"), tmg.get("early"), tmg))
    assert r.get("ok") == 1 and not tmg.get("early")
    assert (r.get("text") or "").count("天气") >= 2, r.get("text")

    # too short -> rejected, no crash
    r, ts, tr = stream_post(b"\x01\x00" * 400, pace_ms=0)
    print("D short stream: %s" % (r,))
    assert r.get("ok") == 0

    print("ALL STREAM TESTS PASSED")


if __name__ == "__main__":
    sys.exit(main())
