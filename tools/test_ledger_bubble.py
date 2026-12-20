# -*- coding: utf-8 -*-
"""Host-side regression for A1 ledger-done screen bubble (no board, no real data writes)."""
import importlib.util
import os
import sys
import types

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
FW = os.path.join(ROOT, "firmware_mp")
sys.path.insert(0, os.path.join(ROOT, "server"))

fails = []


def check(name, cond, detail=""):
    if cond:
        print("PASS", name, detail)
    else:
        fails.append(name)
        print("FAIL", name, detail)


# ---------------- brain wiring (mocked ledger, no disk writes) ----------------
import brain  # noqa: E402

orig = (brain.add_tts, brain.mood.add, brain.ledger.parse_expense, brain.ledger.add_entry,
        brain.ledger.ledger_comment, brain.ledger.summary, brain.ledger.query_comment)
tts_calls, mood_calls, add_calls = [], [], []


def fake_add_tts(result, reply, kind_tag=""):
    result["reply"] = reply
    tts_calls.append(reply)


def fake_parse(text):
    if "??" in text:
        return {"ok": False}
    return {"ok": True, "item": "奶茶", "category": "饮品", "amount": 22.0}


def fake_add_entry(item, category, amount, src="voice"):
    add_calls.append((item, category, amount, src))
    return {"ts": 1234.5, "item": item, "category": category, "amount": amount, "src": src}, 22.0


try:
    brain.add_tts = fake_add_tts
    brain.mood.add = lambda n: mood_calls.append(n)
    brain.ledger.parse_expense = fake_parse
    brain.ledger.add_entry = fake_add_entry
    brain.ledger.ledger_comment = lambda *a: "记好了，今天一共二十二块。"
    brain.ledger.summary = lambda: {"today_total": 0, "today_count": 0,
                                    "month_total": 0, "month_count": 0, "categories": [], "entries": []}
    brain.ledger.query_comment = lambda *a: "今天还没花钱。"
    brain.ledger.LEDGER_EMPTY = "账本还是空的。"

    tts_calls.clear(); mood_calls.clear(); add_calls.clear()
    r = brain.process_text("奶茶 22")
    check("record: kind ledger", r.get("kind") == "ledger", r.get("kind"))
    check("record: screen ledger", r.get("screen") == "ledger", repr(r.get("screen")))
    check("record: structured ledger + reply", r.get("ledger", {}).get("today_total") == 22.0
          and len(tts_calls) == 1 and r.get("reply") == "记好了，今天一共二十二块。", repr(r.get("ledger")))
    check("record: mood +2 + add once", mood_calls == [2] and len(add_calls) == 1, repr((mood_calls, add_calls)))

    tts_calls.clear(); mood_calls.clear(); add_calls.clear()
    r = brain.process_text("记账??")
    check("parse fail: no screen, no add", r.get("kind") == "ledger" and "screen" not in r
          and len(add_calls) == 0, repr(r.get("screen")))

    tts_calls.clear()
    r = brain.process_text("账本")
    check("query: no screen", r.get("kind") == "ledger" and "screen" not in r, repr(r.get("screen")))
finally:
    (brain.add_tts, brain.mood.add, brain.ledger.parse_expense, brain.ledger.add_entry,
     brain.ledger.ledger_comment, brain.ledger.summary, brain.ledger.query_comment) = orig

# ---------------- font glyphs ----------------
spec = importlib.util.spec_from_file_location("font16_check", os.path.join(FW, "font16.py"))
font16 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(font16)
for ch in "记好啦":
    check("glyph " + ch, ord(ch) in font16.GLYPHS and len(font16.GLYPHS[ord(ch)]) == 32, hex(ord(ch)))

# ---------------- screen state (stubbed host framebuffer) ----------------
class _FB:
    def __init__(self, buf, w, h, fmt):
        self.buf, self.w, self.h = buf, w, h
        self.fmt = fmt

    def fill(self, c):
        import struct
        self.buf[:] = struct.pack("<H", c & 0xFFFF) * (self.w * self.h)

    def hline(self, x, y, w, c):
        if y < 0 or y >= self.h:
            return
        for _ in range(max(0, w)):
            if 0 <= x < self.w:
                i = (y * self.w + x) * 2
                self.buf[i] = c & 0xFF
                self.buf[i + 1] = (c >> 8) & 0xFF
            x += 1

    def fill_rect(self, x, y, w, h, c):
        for rr in range(y, y + h):
            self.hline(x, rr, w, c)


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

tm = types.ModuleType("time")
tm.ticks_ms = lambda: 100000
tm.ticks_add = lambda a, b: a + b
tm.ticks_diff = lambda a, b: a - b
tm.sleep_ms = lambda ms: None
sys.modules["time"] = tm

sys.path.insert(0, FW)
import screen  # noqa: E402

check("screen: ledger bubble state registered", "ledger" in screen._BUBBLE_STATES
      and screen._STYLES.get("ledger", (None, None, None, None))[2] == "记好啦", repr(screen._STYLES.get("ledger")))
check("screen: ledger face happy tier", screen._face_mood("ledger") == 2, screen._face_mood("ledger"))
screen._state = "idle"; screen._blink = False; screen._glance = 0; screen._mouth_open = False
screen._draw()
base = bytes(screen._buf)
screen._state = "ledger"
screen._draw()
ledger_buf = bytes(screen._buf)
check("screen: ledger frame renders differently from idle", ledger_buf != base)

screen._ready = True
screen._flush_rect = lambda *a: None
screen._mouth_t = 99000
screen.speak_step()
check("screen: ledger lip-flap animates mouth", bytes(screen._buf) != ledger_buf)

print("\n%s" % ("ALL PASS" if not fails else "FAILED: " + ", ".join(fails)))
sys.exit(1 if fails else 0)
