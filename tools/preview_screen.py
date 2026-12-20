# Host-side preview renderer for firmware_mp/screen.py (scratch tool).
import os, sys, types, struct, zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FW = os.path.join(ROOT, "firmware_mp")
OUT = os.path.join(ROOT, "tools", "preview")

class _FB:
    def __init__(self, buf, w, h, fmt):
        self.buf, self.w, self.h = buf, w, h
    def fill(self, c):
        b = struct.pack("<H", c & 0xFFFF)
        self.buf[:] = b * (self.w * self.h)
    def hline(self, x, y, w, c):
        if y < 0 or y >= self.h: return
        for _ in range(max(0, w)):
            if 0 <= x < self.w:
                i = (y * self.w + x) * 2
                self.buf[i] = c & 0xFF; self.buf[i+1] = (c >> 8) & 0xFF
            x += 1
    def fill_rect(self, x, y, w, h, c):
        for r in range(y, y + h):
            self.hline(x, r, w, c)

fb_mod = types.ModuleType("framebuf")
fb_mod.RGB565 = 1
fb_mod.FrameBuffer = _FB
sys.modules["framebuf"] = fb_mod

class _Pin:
    def __init__(self, *a, **k): pass
    def value(self, *a): pass

mach = types.ModuleType("machine")
mach.Pin = _Pin
mach.SPI = object

class _PWM:
    def __init__(self, *a, **k): pass
    def duty_u16(self, *a): pass

mach.PWM = _PWM
sys.modules["machine"] = mach

import time as _rt
tm = types.ModuleType("time")
tm.ticks_ms = lambda: 100000
tm.ticks_add = lambda a, b: a + b
tm.ticks_diff = lambda a, b: a - b
tm.sleep_ms = lambda ms: None
sys.modules["time"] = tm

sys.path.insert(0, FW)
import screen

def png(path, buf, w, h):
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            i = (y * w + x) * 2
            v = buf[i] | (buf[i+1] << 8)
            v = ((v & 0xFF) << 8) | (v >> 8)  # undo byte swap
            r = (v >> 11) & 0x1F; g = (v >> 5) & 0x3F; b = v & 0x1F
            raw += bytes((r * 255 // 31, g * 255 // 63, b * 255 // 31))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    hdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", hdr) + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))

os.makedirs(OUT, exist_ok=True)
screen._w_clock = "20:15"
screen._w_weather = "rain"
screen._w_today = "122"
screen._w_mood = 68
for st in ("idle", "listen", "think", "speak", "tea", "angry", "song", "sleep", "connect",
           "water", "med", "birthday", "anniversary", "schedule", "ledger", "genshin"):
    screen._state = st
    screen._blink = False
    screen._glance = 0
    screen._mouth_open = False
    screen._song_name = "晴天"
    screen._pos, screen._total = 50, 100
    screen._lamp = 1 if st == "idle" else 0
    screen._draw()
    png(os.path.join(OUT, st + ".png"), screen._buf, screen.W, screen.H)
# weather icon / mood variants on idle
screen._state = "idle"
for cat, mood_v, tag in (("sun", 20, "sun_low"), ("cloud", 90, "cloud_high"), ("snow", 55, "snow_mid")):
    screen._w_weather = cat
    screen._w_mood = mood_v
    screen._draw()
    png(os.path.join(OUT, "widgets_" + tag + ".png"), screen._buf, screen.W, screen.H)
screen._w_weather = "rain"
screen._w_mood = 68
# speak with open mouth variant
screen._state = "speak"; screen._mouth_open = True
screen._draw()
png(os.path.join(OUT, "speak_open.png"), screen._buf, screen.W, screen.H)
# lip-flap frames for reminder bubbles: _draw() gives the closed-mouth frame,
# speak_step() toggles to the open-mouth frame (same path as playback loop).
screen._w_mood = 68
screen._flush_rect = lambda *a: None
for st in ("water", "med", "birthday", "anniversary", "schedule", "ledger"):
    screen._state = st
    screen._mouth_open = False
    screen._draw()
    closed = bytes(screen._buf)
    png(os.path.join(OUT, st + "_closed.png"), screen._buf, screen.W, screen.H)
    screen._ready = True
    screen._mouth_t = 99000
    screen.speak_step()
    opened = bytes(screen._buf)
    png(os.path.join(OUT, st + "_open.png"), screen._buf, screen.W, screen.H)
    xs, ys = [], []
    for y in range(screen.H):
        for x in range(screen.W):
            i = (y * screen.W + x) * 2
            if closed[i:i + 2] != opened[i:i + 2]:
                xs.append(x); ys.append(y)
    bbox = (min(xs), min(ys), max(xs), max(ys)) if xs else None
    print("lipdiff", st, bbox, "px", len(xs))
# idle mini-expression frames (C1)
screen._state = "idle"
screen._blink = False
screen._glance = 0
screen._idle_anim = None
for an in ("happy", "shy", "sleepy", "pout", "hum"):
    screen._idle_anim = an
    screen._draw()
    png(os.path.join(OUT, "idle_" + an + ".png"), screen._buf, screen.W, screen.H)
screen._idle_anim = None
print("preview written to", OUT)
