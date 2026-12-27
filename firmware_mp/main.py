# MicroPython board side: standalone voice assistant client (xiaozhi AI expansion board)
# Wiring (xiaozhi standard): servo 14 | RGB 48 | amp BCLK 15 LRC 16 DIN 7 | mic WS 4 SCK 5 SD 6
# Flow: join hotspot -> VAD listen on mic -> record 16k mono WAV -> POST /voice to PC brain
#       -> apply action (lamp / sleep / volume) -> stream & play returned WAVs -> repeat.
# While a song plays, every ~5 s playback pauses briefly to check the web command queue
# (/cmd) and the mic for voice commands (next / stop / louder / quieter / chat / sleep).

import array
import json
import math
import os
import socket
import time

from machine import I2S, PWM, Pin, reset, reset_cause
try:
    from machine import WDT
except ImportError:
    WDT = None
import neopixel

import config
import netcfg
import screen

ticks_ms = time.ticks_ms
ticks_diff = time.ticks_diff

SERVO_PIN = 14
LED_PIN = 48
AMP_BCLK = 15
AMP_LRC = 16
AMP_DIN = 7
MIC_WS = 4
MIC_SCK = 5
MIC_SD = 6
SR = 16000

HOST = config.HOST
PORT = config.PORT
REC_PATH = "/rec.wav"
VOL_PATH = "/vol.txt"
VOL_DEFAULT = 50
VOL_STEP_KEY = 5           # board volume keys: 20 steps of 5 (0 silent .. 100 max, 50 moderate)
VOL_STEP_REMOTE = 10       # voice / website: 10 steps of 10
VOL_UP_PIN = getattr(config, "VOL_UP_PIN", 38)
VOL_DOWN_PIN = getattr(config, "VOL_DOWN_PIN", 39)
TOKEN = getattr(config, "TOKEN", "")
MAX_REC_MS = 8000
MIN_REC_BYTES = 16000     # 0.5 s of 16k int16 mono
BLOCK_FRAMES = 400        # 25 ms at 16 kHz
SONG_STEP_MS = 5000       # peek for web/voice commands this often while music keeps playing
SONG_DEBUG = False        # print per-peek dead-air stats (set True when tuning playback)
WIN_LISTEN_MS = 380       # mic peek window during a song
WIN_MAX_REC_MS = 3500
SONG_BUF_SIZE = 320 * 1024    # RAM read-ahead buffer (10 s of 16k mono audio), rides out WiFi stalls
SONG_BUF_LOW = 128 * 1024     # top the buffer up again below ~4 s
SONG_BUF_START = 32 * 1024    # prefill before the first sound (~1 s)
SPECIAL_SONG_SCREENS = ("genshin",)   # screen_tag values that replace the song UI

WDT_TIMEOUT_MS = 60000       # hardware watchdog: frozen firmware -> chip resets itself
OFFLINE_RESET_MS = 180000    # WiFi lost this long -> software reset (radio + USB re-enum)
BRAIN_LOST_RESET_MS = 300000 # brain unreachable this long -> software reset

_wdt = None
if WDT is not None:
    try:
        _wdt = WDT(timeout=WDT_TIMEOUT_MS)
    except Exception as e:
        print("WDT init err", repr(e))


def wdt_feed():
    if _wdt is not None:
        _wdt.feed()


netcfg.set_feed(wdt_feed)


servo = PWM(Pin(SERVO_PIN), freq=50)
led = neopixel.NeoPixel(Pin(LED_PIN), 1)
lamp_state = 0
vol = VOL_DEFAULT          # 0..100 (0 silent, 50 moderate, 100 max)
vol_keys = [Pin(VOL_UP_PIN, Pin.IN, Pin.PULL_UP), Pin(VOL_DOWN_PIN, Pin.IN, Pin.PULL_UP)]
_vk_stable = [1, 1]
_vk_cand = [1, 1]
_vk_ts = [0, 0]
_song = None
_sleeping = False
_poll_gap = 600            # ms between /cmd polls in the idle mic wait
_widgets_seen = False
_last_brain_ok = ticks_ms()
BOOT_PIN = 0               # onboard BOOT key: physical one-tap wake while asleep
_boot = Pin(BOOT_PIN, Pin.IN, Pin.PULL_UP)
_boot_down = False


def brain_watchdog():
    if ticks_diff(ticks_ms(), _last_brain_ok) >= BRAIN_LOST_RESET_MS:
        print("RESET brain lost %dms" % BRAIN_LOST_RESET_MS)
        reset()


def _boot_pressed():
    global _boot_down
    if _boot.value() != 0:
        _boot_down = False
        return False
    if _boot_down:
        return False
    time.sleep_ms(40)
    if _boot.value() == 0:
        _boot_down = True
        return True
    return False


def _load_vol():
    try:
        raw = open(VOL_PATH).read().strip()
        if raw.startswith("v2:"):
            v = int(raw[3:])
            return max(0, min(100, (v // 5) * 5))
        old = int(raw)            # legacy -1 / 0 / +1 -> 25 / 50 / 75
        return 25 if old < 0 else (75 if old > 0 else 50)
    except Exception:
        return VOL_DEFAULT


def _save_vol():
    try:
        f = open(VOL_PATH, "w")
        f.write("v2:%d" % vol)
        f.close()
    except Exception:
        pass


vol = _load_vol()
_save_vol()


def angle(deg):
    deg = max(0, min(180, int(deg)))
    us = 500 + deg * 2000 // 180
    servo.duty_u16(us * 65535 // 20000)


def set_led(rgb):
    led[0] = rgb
    led.write()


def show_lamp():
    set_led((80, 0, 0) if lamp_state else (0, 0, 0))
    screen.set_lamp(lamp_state)


SLEEP_RGB = (0, 40, 0)     # steady green: resting
ERROR_RGB = (80, 0, 0)     # red: lamp on, or not connected to the brain


def show_idle(sleeping):
    if sleeping:
        set_led(SLEEP_RGB)
        screen.show("sleep")
    else:
        show_lamp()
        screen.show("idle")


def _vol_emit(nv):
    global vol
    nv = max(0, min(100, nv))
    if nv != vol:
        vol = nv
        _save_vol()
        print("VOL %d" % vol)
        return True
    return False


def adjust_vol(delta):
    if not _vol_emit(vol + delta):
        print("VOL limit %d" % vol)
    return vol


def set_vol(value):
    try:
        nv = int(value)
    except Exception:
        return vol
    nv = max(0, min(100, (nv // 5) * 5))
    _vol_emit(nv)
    return vol


def _vol_key_scan(idx, delta):
    v = vol_keys[idx].value()
    if v != _vk_cand[idx]:
        _vk_cand[idx] = v
        _vk_ts[idx] = ticks_ms()
    elif v != _vk_stable[idx] and ticks_diff(ticks_ms(), _vk_ts[idx]) >= 30:
        _vk_stable[idx] = v
        if v == 0:
            adjust_vol(delta)


def pump_vol_keys():
    _vol_key_scan(0, VOL_STEP_KEY)
    _vol_key_scan(1, -VOL_STEP_KEY)


def tts_gain_q10():
    """(vol/100)^2 in 1/10000 units: 50% -> 0.25x, 100% -> 1.0x, 0% -> silent."""
    return vol * vol


def song_gain_q10():
    """Half of the TTS curve (songs are mastered louder): 50% -> 0.125x, 100% -> 0.5x."""
    return (vol * vol) // 2


def with_token(path):
    if not TOKEN:
        return path
    return path + ("&token=" if "?" in path else "?token=") + TOKEN


# ------------------------------------------------------------------ WAV / mic
def wav_header(data_len):
    return (b"RIFF" + (data_len + 36).to_bytes(4, "little") + b"WAVEfmt " +
            (16).to_bytes(4, "little") + (1).to_bytes(2, "little") +
            (1).to_bytes(2, "little") + (SR).to_bytes(4, "little") +
            (SR * 2).to_bytes(4, "little") + (2).to_bytes(2, "little") +
            (16).to_bytes(2, "little") + b"data" +
            data_len.to_bytes(4, "little"))


_hp_px = 0
_hp_py = 0


def block_pcm(raw):
    """raw: interleaved int32 L,R from INMP441. Return (mono int16 bytes, AC rms in 24-bit scale)."""
    global _hp_px, _hp_py
    a = array.array("i", raw)
    n = len(a) // 2
    out = array.array("h", [0] * n)
    px = _hp_px
    py = _hp_py
    s1 = 0
    s2 = 0
    for j in range(n):
        x = a[2 * j] >> 8
        y = x - px + (py * 97) // 100     # ~76 Hz high-pass: drop mic DC/rumble
        px = x
        py = y
        s1 += y
        s2 += y * y
        v = y >> 6
        if v > 32767:
            v = 32767
        elif v < -32768:
            v = -32768
        out[j] = v
    _hp_px = px
    _hp_py = py
    n = max(n, 1)
    var = s2 // n - (s1 // n) * (s1 // n)
    return bytes(out), int(math.sqrt(var if var > 0 else 0))


def _save_wav(f, pre, data_len):
    f.seek(0)
    f.write(wav_header(data_len))
    f.close()


def listen_and_record(sleep=False):
    """Block until speech is detected, record until silence, save 16k mono WAV. Return path."""
    rx = I2S(0, sck=Pin(MIC_SCK), ws=Pin(MIC_WS), sd=Pin(MIC_SD),
             mode=I2S.RX, bits=32, format=I2S.STEREO, rate=SR, ibuf=32768)
    buf = bytearray(BLOCK_FRAMES * 8)
    try:
        for _ in range(4):
            rx.readinto(buf)              # DMA startup garbage
        base_sum = 0
        base_n = 0
        t_end = ticks_ms() + 600          # settle, estimate noise floor
        while ticks_diff(t_end, ticks_ms()) > 0:
            pump_vol_keys()
            wdt_feed()
            if rx.readinto(buf) < len(buf):
                continue
            _, rms = block_pcm(buf)
            base_sum += rms
            base_n += 1
        baseline = base_sum // max(base_n, 1)
        print("MIC ready baseline=%d%s" % (baseline, " sleep" if sleep else ""))
        hi_mul, hi_floor = (4, 26000) if sleep else (4, 30000)
        lo_mul, lo_floor = (2, 12000) if sleep else (2, 12000)
        # Truly-quiet blocks end recording fast (250 ms); noisy rooms keep 450 ms.
        quiet_floor = max(lo_floor // 3, baseline + 2500)
        need_above = 2 if sleep else 3
        above = 0
        pre = []
        last_poll = ticks_ms()
        while True:
            if rx.readinto(buf) < len(buf):
                continue
            screen.tick()
            pump_vol_keys()
            wdt_feed()
            if not wlan.isconnected():
                raise OSError("wifi lost")
            brain_watchdog()
            if sleep and _boot_pressed():
                print("BOOT wake")
                return ("boot", None)
            if ticks_diff(ticks_ms(), last_poll) >= _poll_gap:
                last_poll = ticks_ms()
                r = poll_cmd()
                if r:
                    return ("result", r)
            pcm, rms = block_pcm(buf)
            th_hi = max(hi_floor, baseline * hi_mul)
            th_lo = max(lo_floor, baseline * lo_mul)
            if rms < th_hi:
                baseline = (baseline * 15 + rms) >> 4
            pre.append(pcm)
            if len(pre) > 6:
                pre.pop(0)
            if rms > th_hi:
                above += 1
            else:
                above = 0
            if above < need_above:
                continue
            # speech detected -> record (also stream PCM to the brain as we go)
            if not sleep:
                screen.show("listen")
            q = ""
            if sleep:
                q = "?mode=sleep"
            elif _song is not None:
                q = "?playing=1"
            up = StreamUp("/voice/stream" + q)
            f = open(REC_PATH, "wb")
            f.write(wav_header(0))
            data_len = 0
            for p in pre:
                f.write(p)
                data_len += len(p)
                up.send(p)
            silent = 0
            quiet = 0
            t0 = ticks_ms()
            while True:
                if rx.readinto(buf) < len(buf):
                    continue
                pump_vol_keys()
                wdt_feed()
                pcm, rms = block_pcm(buf)
                f.write(pcm)
                data_len += len(pcm)
                up.send(pcm)
                if rms < th_lo:
                    silent += 1
                    if rms < quiet_floor:
                        quiet += 1
                else:
                    silent = 0
                    quiet = 0
                if quiet >= 10 or silent >= 18 or ticks_diff(ticks_ms(), t0) >= MAX_REC_MS:
                    break
            _save_wav(f, pre, data_len)
            print("REC %d ms" % (data_len * 1000 // (SR * 2)))
            if data_len >= MIN_REC_BYTES:
                if up.finish():
                    return ("stream", up)
                up.abort()
                return ("voice", REC_PATH)
            up.abort()
            print("REC too short, discard")
            if not sleep:
                screen.show("idle")
            above = 0
            pre = []
    finally:
        rx.deinit()


# ------------------------------------------------------------------ HTTP client
DISCOVERY_PORT = 8002


def discover_host(timeout_ms=2500):
    """Listen briefly for the brain's UDP beacon, so a changed hotspot IP needs no reflash."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.bind(("0.0.0.0", DISCOVERY_PORT))
        s.settimeout(0.25)
        t0 = ticks_ms()
        while ticks_diff(ticks_ms(), t0) < timeout_ms:
            wdt_feed()
            try:
                data, _addr = s.recvfrom(64)
            except OSError:
                continue
            if data.startswith(b"BRAIN:"):
                return data[6:].decode()
    except Exception as e:
        print("discover err", repr(e))
    finally:
        s.close()
    return None


def _connect(timeout=35):
    addr = socket.getaddrinfo(HOST, PORT)[0][-1]
    s = socket.socket()
    s.settimeout(timeout)
    s.connect(addr)
    return s


def _send_all(s, data):
    mv = memoryview(data)
    while len(mv):
        wdt_feed()
        k = s.send(mv)
        if not k:
            raise OSError("send failed")
        mv = mv[k:]


class Reader:
    def __init__(self, sock, initial):
        self.sock = sock
        self.buf = bytearray(initial)
        self.pos = 0

    def read_exact(self, n):
        out = bytearray()
        avail = len(self.buf) - self.pos
        if avail > 0:
            k = min(n, avail)
            out += self.buf[self.pos:self.pos + k]
            self.pos += k
        while len(out) < n:
            wdt_feed()
            c = self.sock.recv(min(2048, n - len(out)))
            if not c:
                break
            out += c
        return bytes(out)


def http_open_get(path, timeout=35):
    s = _connect(timeout)
    _send_all(s, ("GET %s HTTP/1.0\r\nHost: %s\r\n\r\n" % (with_token(path), HOST)).encode())
    data = b""
    while b"\r\n\r\n" not in data:
        wdt_feed()
        c = s.recv(512)
        if not c:
            s.close()
            raise OSError("connection closed")
        data += c
    head, _, rest = data.partition(b"\r\n\r\n")
    status = head.split(b"\r\n", 1)[0]
    if b" 200 " not in status:
        s.close()
        raise OSError("HTTP %s" % status)
    return s, rest


def http_post(path, body, ctype="audio/wav"):
    s = _connect()
    head = ("POST %s HTTP/1.0\r\nHost: %s\r\nContent-Type: %s\r\nContent-Length: %d\r\n\r\n"
            % (with_token(path), HOST, ctype, len(body))).encode()
    _send_all(s, head)
    _send_all(s, body)
    data = b""
    while True:
        wdt_feed()
        c = s.recv(1024)
        if not c:
            break
        data += c
    s.close()
    head, _, resp = data.partition(b"\r\n\r\n")
    return json.loads(resp)


class StreamUp:
    """Chunked-POST raw PCM to /voice/stream while recording; falls back silently."""

    def __init__(self, path):
        self.sock = None
        self.ok = False
        try:
            s = _connect(3)
            head = ("POST %s HTTP/1.1\r\nHost: %s\r\nContent-Type: audio/pcm\r\n"
                    "Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
                    % (with_token(path), HOST)).encode()
            _send_all(s, head)
            self.sock = s
            self.ok = True
        except Exception as e:
            print("STREAM open err", repr(e))

    def send(self, pcm):
        if not self.ok:
            return
        try:
            _send_all(self.sock, ("%x\r\n" % len(pcm)).encode())
            _send_all(self.sock, pcm)
            _send_all(self.sock, b"\r\n")
        except Exception as e:
            print("STREAM send err", repr(e))
            self.abort()

    def finish(self):
        if not self.ok:
            return False
        try:
            _send_all(self.sock, b"0\r\n\r\n")
            return True
        except Exception as e:
            print("STREAM finish err", repr(e))
            self.abort()
            return False

    def read_resp(self):
        s = self.sock
        self.sock = None
        self.ok = False
        if s is None:
            raise OSError("stream closed")
        s.settimeout(35)
        data = b""
        while True:
            wdt_feed()
            c = s.recv(1024)
            if not c:
                break
            data += c
        s.close()
        head, _, resp = data.partition(b"\r\n\r\n")
        return json.loads(resp)

    def abort(self):
        self.ok = False
        s = self.sock
        self.sock = None
        if s is not None:
            try:
                s.close()
            except Exception:
                pass


def http_get_text(path, timeout=35):
    s, rest = http_open_get(path, timeout)
    try:
        data = bytearray(rest)
        while True:
            wdt_feed()
            c = s.recv(1024)
            if not c:
                break
            data += c
        return bytes(data).decode()
    finally:
        s.close()


def poll_cmd(timeout=2):
    """Poll the brain for a website command already processed for this board."""
    global _poll_gap, _widgets_seen, _last_brain_ok
    try:
        obj = json.loads(http_get_text("/cmd?vol=%d&sleep=%d&lamp=%d&playing=%d" % (
            vol, 1 if _sleeping else 0, lamp_state, 1 if _song is not None else 0), timeout))
        _poll_gap = 600
        _last_brain_ok = ticks_ms()
        wd = obj.get("widgets")
        if wd:
            try:
                screen.set_widgets(wd.get("clock"), wd.get("weather"),
                                   wd.get("today"), wd.get("mood"))
                if not _widgets_seen:
                    _widgets_seen = True
                    print("WIDGETS %s %s %s %s" % (wd.get("clock"), wd.get("weather"),
                                                   wd.get("today"), wd.get("mood")))
            except Exception as e:
                print("widgets err", repr(e))
        r = obj.get("result")
        if r:
            print("PUSH action=%s" % r.get("action"))
            return r
    except Exception as e:
        _poll_gap = 4000
        print("cmd poll err", repr(e))
    return None


# ------------------------------------------------------------------ audio out
TX_IBUF = 32768


def make_tx(rate):
    return I2S(1, sck=Pin(AMP_BCLK), ws=Pin(AMP_LRC), sd=Pin(AMP_DIN),
               mode=I2S.TX, bits=16, format=I2S.STEREO, rate=rate, ibuf=TX_IBUF)


def tx_drain(rate, extra_ms=80):
    """I2S.write() blocks until the samples have been played (measured: 64 ms
    of audio = 62 ms in write), so only a short guard is needed before deinit
    to keep the last DMA block from being clipped."""
    time.sleep_ms(extra_ms)


def read_wav_head(rd):
    """Parse RIFF header. Return (rate, data_len)."""
    riff = rd.read_exact(12)
    if riff[:4] != b"RIFF" or riff[8:12] != b"WAVE":
        raise OSError("not wav")
    channels = 1
    rate = SR
    bits = 16
    while True:
        h = rd.read_exact(8)
        if len(h) < 8:
            raise OSError("no data chunk")
        cid = h[:4]
        csz = int.from_bytes(h[4:8], "little")
        if cid == b"fmt ":
            fmt = rd.read_exact(csz)
            channels = int.from_bytes(fmt[2:4], "little")
            rate = int.from_bytes(fmt[4:8], "little")
            bits = int.from_bytes(fmt[14:16], "little")
        elif cid == b"data":
            if bits != 16 or channels != 1:
                raise OSError("unsupported wav %d bit %d ch" % (bits, channels))
            return rate, csz
        else:
            rd.read_exact(csz)


def http_get_bytes(path, timeout=35):
    s, rest = http_open_get(path, timeout)
    try:
        data = bytearray(rest)
        while True:
            wdt_feed()
            c = s.recv(4096)
            if not c:
                break
            data += c
        return data
    finally:
        s.close()


def parse_wav_mem(data):
    """Parse an in-RAM 16k mono WAV. Return (rate, pcm_offset, data_len)."""
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise OSError("not wav")
    i = 12
    rate = SR
    ch = 1
    bits = 16
    while i + 8 <= len(data):
        cid = bytes(data[i:i + 4])
        csz = int.from_bytes(data[i + 4:i + 8], "little")
        body = i + 8
        if cid == b"fmt ":
            ch = int.from_bytes(data[body + 2:body + 4], "little")
            rate = int.from_bytes(data[body + 4:body + 8], "little")
            bits = int.from_bytes(data[body + 14:body + 16], "little")
            if bits != 16 or ch != 1:
                raise OSError("unsupported wav %d bit %d ch" % (bits, ch))
        elif cid == b"data":
            if csz > len(data) - body:
                csz = len(data) - body
            return rate, body, csz
        i = body + csz + (csz & 1)
    raise OSError("no data chunk")


def play_wav(path):
    """Download a short 16k mono WAV fully into RAM, then play it on the amp.

    Buffering the whole reply decouples playback from WiFi jitter, and reusing
    the stereo output buffer avoids per-chunk allocations (no GC gaps).
    """
    t0 = ticks_ms()
    data = http_get_bytes(path)
    rate, off, data_len = parse_wav_mem(data)
    print("PERF tts_open %dms %dKB" % (ticks_diff(ticks_ms(), t0), len(data) // 1024))
    audio = make_tx(rate)
    n_s = 512                                   # 32 ms per chunk at 16 kHz
    out = array.array("h", [0] * (n_s * 2))
    end = off + data_len
    p = off
    try:
        while p < end:
            pump_vol_keys()
            wdt_feed()
            q = p + n_s * 2
            if q > end:
                q = end
            if (q - p) & 1:
                q -= 1
            if q <= p:
                break
            a = array.array("h", data[p:q])
            k = 0
            g = tts_gain_q10()
            for v in a:
                w = (v * g) // 10000
                out[k] = w
                out[k + 1] = w
                k += 2
            audio.write(memoryview(out)[:k])
            screen.speak_step()
            p = q
        audio.write(array.array("h", [0] * (rate * 2 // 5)))   # 200 ms tail silence
        tx_drain(rate)
    finally:
        audio.deinit()


def play_audio_list(audios, song_name, sleeping, screen_tag=None, loop=False):
    """Play response audio URLs in order; song URLs are opened for streaming."""
    talking = screen_tag if screen_tag in (
        "tea", "angry", "water", "med", "birthday", "anniversary", "schedule", "ledger") else "speak"
    for url in audios:
        if "/song_" in url:
            open_song(url)
            scr = screen_tag if screen_tag in SPECIAL_SONG_SCREENS else None
            if _song is not None:
                _song["screen"] = scr
                _song["loop"] = bool(loop)
            if scr:
                screen.show(scr)
            else:
                screen.show_song(song_name or "", _song["total"] if _song else 0)
        else:
            if not sleeping:
                set_led((0, 60, 0))          # green: speaking
                screen.show(talking)
            else:
                screen.show("sleep")
            play_wav(url)


def wait_followup_and_play(resp, sleeping):
    """Chat replies sent with more=1: the brain pushes the remaining sentences
    to the outbox while the first sentence plays. Wait briefly for them."""
    rounds = 0
    while resp.get("more") and _song is None and not sleeping and rounds < 2:
        rounds += 1
        nxt = None
        t_wait = ticks_ms()
        while ticks_diff(ticks_ms(), t_wait) < 2500:
            wdt_feed()
            nxt = poll_cmd()
            if nxt:
                break
            time.sleep_ms(60)
        if not nxt:
            print("MORE timeout")
            break
        print("MORE audios=%d" % len(nxt.get("audios", [])))
        play_audio_list(nxt.get("audios", []), nxt.get("song"), sleeping,
                        nxt.get("screen"), nxt.get("loop"))
        resp = nxt
    return resp


def open_song(url):
    global _song
    t0 = ticks_ms()
    s, rest = http_open_get(url)
    rd = Reader(s, rest)
    try:
        rate, data_len = read_wav_head(rd)
    except Exception:
        s.close()
        raise
    s.settimeout(0)                       # non-blocking streaming from here on
    buf = bytearray(SONG_BUF_SIZE)
    pre = rd.buf[rd.pos:]
    if len(pre) > data_len:
        pre = pre[:data_len]
    buf[0:len(pre)] = pre
    _song = {"sock": s, "rate": rate, "left": data_len - len(pre), "total": data_len // 2,
             "url": url, "pos": 0, "buf": buf, "lo": 0, "hi": len(pre),
             "eof": False, "out": array.array("h", [0] * (1024 * 2)),
             "echo_avg": 15000}
    print("PERF song_open %dms" % ticks_diff(ticks_ms(), t0))


def close_song():
    global _song
    if _song is not None:
        try:
            _song["sock"].close()
        except Exception:
            pass
        _song = None


def song_prefetch(st, want=8192):
    """Drain whatever song data is already waiting into the RAM read-ahead buffer.

    The song socket is non-blocking so feeding I2S never stalls on WiFi jitter.
    """
    buf = st["buf"]
    got = 0
    while got < want and not st["eof"] and st["left"] > 0:
        wdt_feed()
        if st["hi"] + 8192 > len(buf):
            if st["lo"] > 0:
                n = st["hi"] - st["lo"]
                buf[0:n] = buf[st["lo"]:st["hi"]]
                st["lo"] = 0
                st["hi"] = n
            if st["hi"] + 8192 > len(buf):
                return
        try:
            c = st["sock"].recv(8192)
        except OSError as e:
            if e.args and e.args[0] == 11:      # EAGAIN: nothing new yet
                return
            print("song recv err", repr(e))
            st["eof"] = True
            return
        if not c:
            st["eof"] = True
            return
        if len(c) > st["left"]:
            c = c[:st["left"]]
        st["left"] -= len(c)
        buf[st["hi"]:st["hi"] + len(c)] = c
        st["hi"] += len(c)
        got += len(c)


def song_feed(st, audio, frames):
    """Send up to `frames` mono samples from the RAM buffer to I2S. Return samples written."""
    take = frames * 2
    avail = st["hi"] - st["lo"]
    if avail < take:
        take = avail
    take -= take & 1
    if take <= 0:
        return 0
    a = array.array("h", st["buf"][st["lo"]:st["lo"] + take])
    st["lo"] += take
    out = st["out"]
    k = 0
    pump_vol_keys()
    wdt_feed()
    g = song_gain_q10()
    for v in a:
        w = (v * g) // 10000
        out[k] = w
        out[k + 1] = w
        k += 2
    audio.write(memoryview(out)[:k])
    st["pos"] += len(a)
    return len(a)


def song_poll(st, audio):
    """Every SONG_STEP_MS of music: poll /cmd, then peek at the mic while audio
    keeps being fed in between RX reads.

    I2S.write() blocks for the audio duration, so the only dead air here is
    poll_cmd (~30 ms) plus the small CPU cost of block_pcm. Each loop iteration
    writes 32 ms of music first, then rx.readinto() finds the 25 ms mic block
    already buffered in RX DMA and returns immediately.

    Returns (event, audio): event is ("result", r) | ("voice", wav_path) | None.
    On an event TX has been stopped (audio is None); otherwise audio keeps playing.
    """
    t_entry = ticks_ms()
    pos0 = st["pos"]
    r = poll_cmd(1)
    t_poll = ticks_diff(ticks_ms(), t_entry)
    if r:
        audio.deinit()
        return ("result", r), None
    rx = I2S(0, sck=Pin(MIC_SCK), ws=Pin(MIC_WS), sd=Pin(MIC_SD),
             mode=I2S.RX, bits=32, format=I2S.STEREO, rate=SR, ibuf=32768)
    buf = bytearray(BLOCK_FRAMES * 8)
    try:
        for _ in range(3):                          # flush DMA startup garbage
            song_feed(st, audio, 512)
            rx.readinto(buf)
        t0 = ticks_ms()
        above = 0
        pre = []
        maxr = 0
        echo_avg = st.get("echo_avg", 20000)
        th = max(45000, echo_avg * 5 // 2)
        sum_r = 0
        cnt_r = 0
        while ticks_diff(ticks_ms(), t0) < WIN_LISTEN_MS:
            if not wlan.isconnected():
                raise OSError("wifi lost")
            wdt_feed()
            if rx.readinto(buf) < len(buf):
                continue
            pcm, rms = block_pcm(buf)
            if rms > maxr:
                maxr = rms
            sum_r += rms
            cnt_r += 1
            if rms > th:
                above += 1
            else:
                above = 0
            pre.append(pcm)
            if len(pre) > 4:
                pre.pop(0)
            if above >= 3:
                break
            song_feed(st, audio, 512)
            if st["hi"] - st["lo"] < SONG_BUF_LOW and not st["eof"] and st["left"] > 0:
                song_prefetch(st)
        if cnt_r:
            st["echo_avg"] = (echo_avg * 3 + sum_r // cnt_r) // 4
        detected = above >= 3
        if SONG_DEBUG:
            elapsed = ticks_diff(ticks_ms(), t_entry)
            audio_ms = (st["pos"] - pos0) * 1000 // st["rate"]
            print("POLL poll=%dms win=%dms dead=%dms blocks=%d max=%d avg=%d th=%d det=%s" % (
                t_poll, elapsed - t_poll, elapsed - audio_ms, cnt_r, maxr,
                sum_r // max(cnt_r, 1), th, detected))
        if not detected:
            return None, audio
        print("WIN hit max=%d echo=%d th=%d" % (maxr, st["echo_avg"], th))
        # Voice over the music: cut playback right away, then record the command cleanly.
        audio.deinit()
        audio = None
        f = open(REC_PATH, "wb")
        f.write(wav_header(0))
        data_len = 0
        for p in pre:
            f.write(p)
            data_len += len(p)
        silent = 0
        quiet = 0
        t0 = ticks_ms()
        while True:
            if rx.readinto(buf) < len(buf):
                continue
            wdt_feed()
            pcm, rms = block_pcm(buf)
            f.write(pcm)
            data_len += len(pcm)
            if rms < 18000:
                silent += 1
                if rms < 9000:
                    quiet += 1
            else:
                silent = 0
                quiet = 0
            if quiet >= 7 or silent >= 14 or ticks_diff(ticks_ms(), t0) >= WIN_MAX_REC_MS:
                break
        _save_wav(f, pre, data_len)
        print("WIN REC %d ms" % (data_len * 1000 // (SR * 2)))
        if data_len >= 8000:
            return ("voice", REC_PATH), None
        audio = make_tx(st["rate"])
        return None, audio
    finally:
        rx.deinit()


def song_play_step():
    """Stream the open song into I2S; every ~5 s of audio check /cmd and the mic.

    I2S.write() blocks in real time, so the feed loop is the audio clock: keep
    feeding from the RAM buffer and pause only briefly for song_poll.
    Returns ("result", r) | ("voice", wav_path) | ("ended", None).
    Song stays open in _song so playback resumes from the same position afterwards.
    """
    st = _song
    if st is None:
        return ("ended", None)
    rate = st["rate"]
    audio = make_tx(rate)
    step_samples = SONG_STEP_MS * rate // 1000
    next_peek = st["pos"] + step_samples
    try:
        while st["hi"] - st["lo"] < SONG_BUF_START and not st["eof"] and st["left"] > 0:
            if not wlan.isconnected():
                raise OSError("wifi lost")
            wdt_feed()
            brain_watchdog()
            song_prefetch(st)
            if st["hi"] - st["lo"] < SONG_BUF_START:
                time.sleep_ms(10)
        while True:
            if not wlan.isconnected():
                raise OSError("wifi lost")
            brain_watchdog()
            avail = st["hi"] - st["lo"]
            if avail <= 0:
                if st["eof"] or st["left"] <= 0:
                    break
                song_prefetch(st)
                if st["hi"] - st["lo"] <= 0:
                    wdt_feed()
                    time.sleep_ms(20)
                continue
            if avail < SONG_BUF_LOW and not st["eof"] and st["left"] > 0:
                song_prefetch(st)
            n = song_feed(st, audio, 1024)
            if n <= 0:
                continue
            if st["pos"] >= next_peek:
                next_peek = st["pos"] + step_samples
                ev, audio = song_poll(st, audio)
                if ev is not None:
                    return ev
                screen.set_progress(st["pos"], st["total"])
        if audio is not None:
            audio.write(array.array("h", [0] * (rate * 2 // 5)))   # 200 ms tail silence
            tx_drain(rate)
        return ("ended", None)
    finally:
        if audio is not None:
            try:
                audio.deinit()
            except Exception:
                pass


# ------------------------------------------------------------------ WiFi
wlan = netcfg.wlan


def wifi_connect(timeout_ms=12000):
    return netcfg.connect(timeout_ms=timeout_ms)


def enter_wifi_setup():
    print("WIFI unavailable -> SoftAP setup")
    set_led((0, 24, 60))
    try:
        screen.show("connect")
    except Exception:
        pass
    netcfg.provision(feed=wdt_feed)
    wdt_feed()


def main():
    global lamp_state, HOST, _sleeping, _last_brain_ok
    set_led(ERROR_RGB)                           # red while not connected to the brain
    angle(0)
    try:
        screen.init()
    except Exception as e:
        print("SCREEN init err", repr(e))
    wlan.active(True)
    netcfg.seed_wifi_file()
    print("BOOT voice assistant -> http://%s:%d rc=%d vol=%d" % (HOST, PORT, reset_cause(), vol))
    if not wifi_connect():
        enter_wifi_setup()
    d = discover_host()
    if d:
        HOST = d
    print("HOST %s (%s)" % (HOST, "discovered" if d else "from config"))
    hello_since = ticks_ms()
    while True:
        try:
            print("HELLO", http_get_text("/hello")[:80])
            break
        except Exception as e:
            print("hello err", repr(e))
            wdt_feed()
            set_led(ERROR_RGB)
            time.sleep_ms(400)
            set_led((20, 0, 0))
            time.sleep_ms(200)
            d = discover_host(1500)
            if d:
                HOST = d
            if ticks_diff(ticks_ms(), hello_since) >= BRAIN_LOST_RESET_MS:
                print("RESET hello lost %dms" % BRAIN_LOST_RESET_MS)
                reset()
    _last_brain_ok = ticks_ms()
    # Connected: back to idle indicator (off, or red when the desk lamp is marked on).
    show_idle(False)
    print("READY")
    sleeping = False
    wifi_lost_since = None
    while True:
        try:
            if not wlan.isconnected():
                if wifi_lost_since is None:
                    wifi_lost_since = ticks_ms()
                screen.show("connect")
                if not sleeping:
                    set_led(ERROR_RGB)
                if not wifi_connect():
                    if ticks_diff(ticks_ms(), wifi_lost_since) >= OFFLINE_RESET_MS:
                        print("RESET offline %dms" % ticks_diff(ticks_ms(), wifi_lost_since))
                        reset()
                    show_idle(sleeping)
                    time.sleep_ms(500)
                    wdt_feed()
                    continue
                d = discover_host()
                if d:
                    HOST = d
                wifi_lost_since = None
                _last_brain_ok = ticks_ms()
                show_idle(sleeping)
            wdt_feed()

            if _song is not None:
                if not sleeping:
                    set_led((0, 60, 0))              # green: playing music
                    screen.show(_song.get("screen") or "song")
                kind, payload = song_play_step()
                if kind == "ended":
                    loop_url = _song["url"] if (_song and _song.get("loop")) else None
                    loop_scr = _song.get("screen") if _song else None
                    close_song()
                    if loop_url:
                        try:
                            open_song(loop_url)
                            _song["loop"] = True
                            _song["screen"] = loop_scr
                            print("SONG loop")
                            continue
                        except Exception as e:
                            print("SONG loop err", repr(e))
                            close_song()
                    print("SONG done")
                    show_idle(sleeping)
                    time.sleep_ms(150)
                    continue
            else:
                kind, payload = listen_and_record(sleeping)

            t_post = ticks_ms()
            if kind == "boot":
                resp = http_post("/text?mode=sleep",
                                 json.dumps({"text": "醒醒"}).encode("utf-8"),
                                 "application/json")
            elif kind == "result":
                resp = payload                       # website command pushed by the brain
            elif kind == "stream":
                try:
                    resp = payload.read_resp()
                    try:
                        os.remove(REC_PATH)
                    except Exception:
                        pass
                except Exception as e:
                    print("STREAM resp err", repr(e))
                    payload.abort()
                    f = open(REC_PATH, "rb")
                    wav = f.read()
                    f.close()
                    try:
                        os.remove(REC_PATH)
                    except Exception:
                        pass
                    if sleeping:
                        resp = http_post("/voice?mode=sleep", wav, "audio/wav")
                    elif _song is not None:
                        resp = http_post("/voice?playing=1", wav, "audio/wav")
                    else:
                        resp = http_post("/voice", wav, "audio/wav")
            else:
                if not sleeping:
                    set_led((0, 0, 60))              # blue: thinking
                    screen.show("think")
                else:
                    set_led((0, 0, 0))
                f = open(payload, "rb")
                wav = f.read()
                f.close()
                try:
                    os.remove(payload)
                except Exception:
                    pass
                if sleeping:
                    resp = http_post("/voice?mode=sleep", wav, "audio/wav")
                elif _song is not None:
                    resp = http_post("/voice?playing=1", wav, "audio/wav")
                else:
                    resp = http_post("/voice", wav, "audio/wav")
            print("PERF brain %dms" % ticks_diff(ticks_ms(), t_post))

            print("RESP ok=%s text=%s action=%s reply=%s" % (
                resp.get("ok"), resp.get("text"), resp.get("action"), resp.get("reply")))
            if not resp.get("ok"):
                if not sleeping:
                    set_led((80, 0, 0))
                    time.sleep_ms(200)
                    show_lamp()
                screen.show("sleep" if sleeping else "idle")
                continue

            act = resp.get("action", "none")
            if act == "ignore":
                show_idle(sleeping)
                time.sleep_ms(100)
                continue

            if act == "sleep":
                close_song()
                sleeping = True
                _sleeping = True
                set_led(SLEEP_RGB)
            elif act == "wake":
                sleeping = False
                _sleeping = False
                show_lamp()
            elif act == "lamp_on":
                lamp_state = 1
                show_lamp()
            elif act == "lamp_off":
                lamp_state = 0
                show_lamp()
            elif act == "vol_up":
                adjust_vol(VOL_STEP_REMOTE)
                show_idle(sleeping)
            elif act == "vol_down":
                adjust_vol(-VOL_STEP_REMOTE)
                show_idle(sleeping)
            elif act == "vol_set":
                set_vol(resp.get("vol"))
                show_idle(sleeping)
            elif act == "stop_song":
                close_song()
            elif act == "play_song":
                close_song()

            play_audio_list(resp.get("audios", []), resp.get("song"), sleeping,
                            resp.get("screen"), resp.get("loop"))
            resp = wait_followup_and_play(resp, sleeping)

            if _song is None:
                show_idle(sleeping)
            time.sleep_ms(150)
        except Exception as e:
            print("ERR", repr(e))
            close_song()
            if isinstance(e, OSError):
                d = discover_host(1500)
                if d and d != HOST:
                    HOST = d
                    print("HOST", HOST)
            if not sleeping:
                set_led((80, 0, 0))
                time.sleep_ms(250)
                set_led((0, 0, 0))
                time.sleep_ms(250)
            show_idle(sleeping)
            time.sleep_ms(500)


main()
