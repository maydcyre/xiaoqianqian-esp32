# 1.54" 240x240 ST7789 (SPI) UI for 小千千 (千问大小姐 pixel portrait).
# Expansion board GT-44P-V1.2.1 wiring: SCL=21 SDA=47 RES=45 DC=40 CS=41 BLK=42, use SPI(1).
# Full-frame 240*240 RGB565 framebuffer (115 KB); framebuf stores RGB565 little-endian,
# so all colors are byte-swapped before drawing and the raw buffer is sent to the panel.

import math
import time

import framebuf
from machine import PWM, Pin, SPI

import font16
import genshin_img

W = 240
H = 240

_SCL, _SDA, _RST, _DC, _CS, _BLK = 21, 47, 45, 40, 41, 42


def _sw(c):
    return ((c & 0xFF) << 8) | (c >> 8)


def _rgb(r, g, b):
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)


def _col(r, g, b):
    return _sw(_rgb(r, g, b))


def _mk(raw):
    return {k: _col(*v) for k, v in raw.items()}


def _map_pal(raw, fn):
    return {k: _col(*fn(v)) for k, v in raw.items()}


def _dim(c):
    return (c[0] * 42 // 100, c[1] * 44 // 100, c[2] * 58 // 100 + 10)


def _gray(c):
    g = (c[0] * 3 + c[1] * 5 + c[2]) // 9
    return (g - 6 if g > 10 else 0, g - 4 if g > 8 else 0, min(255, g + 10))


# state -> (background rgb, accent rgb, label, text rgb)
_STYLES = {
    "idle": ((255, 226, 238), (224, 86, 132), "待机", (110, 48, 84)),
    "listen": ((206, 234, 255), (56, 132, 220), "在听", (32, 84, 160)),
    "think": ((255, 242, 198), (226, 146, 36), "思考中", (150, 92, 18)),
    "speak": ((208, 248, 222), (44, 164, 108), "说话中", (18, 112, 72)),
    "song": ((232, 218, 255), (114, 78, 196), "放歌中", (82, 52, 158)),
    "tea": ((255, 240, 218), (204, 126, 56), "辛苦啦", (122, 70, 22)),
    "angry": ((255, 224, 224), (216, 64, 64), "不许加班", (132, 30, 30)),
    "water": ((212, 238, 255), (44, 136, 216), "该喝水", (24, 82, 144)),
    "med": ((216, 246, 234), (36, 156, 116), "该吃药啦", (16, 102, 76)),
    "birthday": ((255, 228, 240), (228, 84, 146), "生日快乐", (138, 34, 82)),
    "anniversary": ((255, 234, 224), (220, 108, 78), "纪念日快乐", (132, 54, 32)),
    "schedule": ((255, 246, 210), (206, 142, 32), "到点啦", (120, 80, 16)),
    "ledger": ((246, 244, 226), (52, 140, 114), "记好啦", (26, 96, 80)),
    "sleep": ((24, 28, 64), (184, 190, 230), "睡觉中", (196, 200, 240)),
    "connect": ((214, 218, 228), (92, 102, 122), "连接中", (64, 72, 92)),
}

_PAL_RAW = {
    "hair_d": (92, 102, 204), "hair_m": (140, 149, 236), "hair_l": (196, 202, 252),
    "skin": (255, 246, 240), "skin_sh": (241, 215, 208), "skin_edge": (224, 188, 184),
    "white": (252, 252, 255), "white_edge": (198, 204, 236),
    "hat_d": (40, 48, 112), "hat_m": (58, 74, 160), "hat_hl": (104, 122, 212),
    "gem": (48, 84, 214), "gem_lt": (140, 168, 254),
    "navy": (44, 56, 116), "blue": (72, 98, 214), "blue_lt": (132, 150, 244),
    "feature": (58, 44, 92), "lash": (46, 36, 98),
    "iris": (116, 96, 232), "iris_d": (82, 64, 188), "iris_lt": (190, 178, 255),
    "pupil": (44, 34, 104), "blush": (255, 178, 202),
    "mouth": (178, 88, 126), "tongue": (255, 150, 172), "tie": (86, 104, 222),
}
_PAL_NORMAL = _mk(_PAL_RAW)
_PAL_SLEEP = _map_pal(_PAL_RAW, _dim)
_PAL_CONNECT = _map_pal(_PAL_RAW, _gray)

C_WHITE = _col(255, 255, 255)
C_LAMP_ON = _col(255, 208, 64)
C_LAMP_BASE = _col(150, 140, 150)
C_LAMP_OFF = _col(196, 196, 206)
C_ZZZ = _col(238, 232, 164)
C_STAR = _col(150, 156, 206)
C_BAR_BG = _col(255, 255, 255)
C_BAR_FG = _col(114, 78, 196)
C_NOTE = _col(114, 78, 196)
C_SUN = _col(255, 204, 56)
C_SUN_HL = _col(255, 240, 164)
C_SUN_RAY = _col(238, 152, 32)
C_CLOUD = _col(250, 252, 255)
C_CLOUD_ED = _col(146, 160, 200)
C_RAIN = _col(72, 132, 232)
C_SNOW = _col(104, 154, 240)
C_COIN = _col(244, 188, 52)
C_COIN_ED = _col(190, 128, 30)
C_COIN_HL = _col(255, 234, 156)
C_HEART = _col(232, 72, 118)
C_TRACK = _col(255, 255, 255)
C_TRACK_ED = _col(214, 182, 204)
C_MOOD_LO = _col(128, 148, 188)
C_MOOD_MID = _col(232, 96, 148)
C_MOOD_HI = _col(246, 72, 108)
C_CUP_TEA = _col(232, 186, 128)
C_CUP_TEA_D = _col(196, 142, 88)
C_CUP_LID = _col(255, 238, 242)
C_CUP_LID_ED = _col(232, 162, 188)
C_CUP_STRAW = _col(238, 104, 142)
C_PEARL = _col(88, 58, 40)
C_ANGER = _col(232, 48, 60)
C_STEAM = _col(220, 140, 150)
C_BUBBLE_BG = _col(255, 252, 255)
C_WATER = _col(72, 156, 232)
C_WATER_LT = _col(178, 224, 255)
C_MED_RED = _col(232, 72, 88)
C_CAKE = _col(255, 212, 134)
C_CAKE_TOP = _col(255, 246, 250)
C_CAKE_DOT = _col(232, 96, 148)
C_FLAME = _col(255, 190, 48)
C_FLAME_IN = _col(255, 236, 150)
C_HEART2 = _col(255, 158, 186)
C_PLATE = _col(196, 206, 226)
C_IDLE_NOTE = _col(214, 78, 126)
C_IDLE_Z = _col(132, 104, 190)
C_NOTEBOOK_D = _col(30, 104, 88)
C_NOTEBOOK_LINE = _col(186, 220, 214)
C_NOTEBOOK_RING = _col(255, 232, 150)
C_PENCIL = _col(255, 198, 72)
C_PENCIL_TIP = _col(96, 72, 68)

# backlight PWM (BLK) levels: 16-bit duty; idle auto-dim after 12s, sleep after 3s
_BL_FULL = 65535
_BL_DIM = 13107
_BL_SLEEP = 5243
_IDLE_DIM_MS = 12000
_SLEEP_DIM_MS = 3000

_buf = bytearray(W * H * 2)
_fb = framebuf.FrameBuffer(_buf, W, H, framebuf.RGB565)

_spi = None
_cs = None
_dc = None
_rst = None
_blk = None

_state = "connect"
_setup_info = None
_song_name = ""
_pos = 0
_total = 0
_lamp = 0
_blink = False
_last_blink = 0
_blink_t0 = 0
_mouth_open = False
_mouth_t = 0
_glance = 0
_glance_until = 0
_next_glance = 0
_ready = False
_pwm = None
_bl_level = _BL_FULL
_state_t = 0
_idle_anim = None
_idle_anim_t0 = 0
_idle_anim_until = 0
_next_anim = 0
_last_anim = None

# HUD widgets (clock / weather icon / today's ledger / mood bar)
_w_clock = ""
_w_weather = ""
_w_today = ""
_w_mood = -1
_BUBBLE_STATES = ("water", "med", "birthday", "anniversary", "schedule", "ledger")
_W_VIEW = ("idle", "listen", "think", "speak", "tea", "angry", "song") + _BUBBLE_STATES
_SPECIAL_IMAGES = {"genshin": genshin_img}
_W_RECTS = {
    "clock": (4, 24, 52, 18),
    "today": (4, 43, 48, 12),
    "weather": (204, 28, 32, 24),
    "mood": (191, 55, 48, 8),
}
_TINY = {
    "0": ("111", "101", "101", "101", "111"),
    "1": ("010", "110", "010", "010", "111"),
    "2": ("111", "001", "111", "100", "111"),
    "3": ("111", "001", "111", "001", "111"),
    "4": ("101", "101", "111", "001", "001"),
    "5": ("111", "100", "111", "001", "111"),
    "6": ("111", "100", "111", "101", "111"),
    "7": ("111", "001", "001", "010", "010"),
    "8": ("111", "101", "111", "101", "111"),
    "9": ("111", "101", "111", "001", "111"),
    ":": ("0", "1", "0", "1", "0"),
    "+": ("000", "010", "111", "010", "000"),
    ".": ("0", "0", "0", "0", "1"),
}
_HEART = (".XX...XX.", "XXXX.XXXX", "XXXXXXXXX", "XXXXXXXXX",
          ".XXXXXXX.", "..XXXXX..", "...XXX...", "....X....")


def _cmd(c, data=None):
    _cs.value(0)
    _dc.value(0)
    _spi.write(bytes([c]))
    if data is not None:
        _dc.value(1)
        _spi.write(data)
    _cs.value(1)


def init(baud=40_000_000):
    global _spi, _cs, _dc, _rst, _blk, _ready, _pwm, _bl_level
    _blk = Pin(_BLK, Pin.OUT)
    _cs = Pin(_CS, Pin.OUT)
    _dc = Pin(_DC, Pin.OUT)
    _rst = Pin(_RST, Pin.OUT)
    _blk.value(0)
    _cs.value(1)
    _dc.value(1)
    _rst.value(1)
    time.sleep_ms(10)
    _rst.value(0)
    time.sleep_ms(20)
    _rst.value(1)
    time.sleep_ms(120)
    _spi = SPI(1, baudrate=baud, polarity=0, phase=0, sck=Pin(_SCL), mosi=Pin(_SDA))
    _cmd(0x01)
    time.sleep_ms(150)
    _cmd(0x11)
    time.sleep_ms(120)
    _cmd(0x3A, b"\x55")       # RGB565
    _cmd(0x36, b"\x00")
    _cmd(0x21)               # INVON (required by this panel)
    _cmd(0x13)
    _cmd(0x29)
    time.sleep_ms(50)
    try:
        _pwm = PWM(_blk, freq=1000)
        _pwm.duty_u16(_BL_FULL)
    except Exception as e:
        print("BL PWM err", repr(e))
        _pwm = None
        _blk.value(1)
    _ready = True
    _draw()
    _flush()
    print("SCREEN ready %dx%d spi=%d" % (W, H, baud))


def _set_bl(level):
    global _bl_level
    if _pwm is None or level == _bl_level:
        return
    _bl_level = level
    _pwm.duty_u16(level)


def _flush():
    _cmd(0x2A, b"\x00\x00\x00\xef")
    _cmd(0x2B, b"\x00\x00\x00\xef")
    _cs.value(0)
    _dc.value(0)
    _spi.write(b"\x2c")
    _dc.value(1)
    mv = memoryview(_buf)
    step = 16384
    for i in range(0, len(_buf), step):
        _spi.write(mv[i:i + step])
    _cs.value(1)


def _flush_rect(x, y, w, h):
    x1 = x + w - 1
    y1 = y + h - 1
    _cmd(0x2A, bytes([x >> 8, x & 0xFF, x1 >> 8, x1 & 0xFF]))
    _cmd(0x2B, bytes([y >> 8, y & 0xFF, y1 >> 8, y1 & 0xFF]))
    _cs.value(0)
    _dc.value(0)
    _spi.write(b"\x2c")
    _dc.value(1)
    mv = memoryview(_buf)
    for r in range(y, y + h):
        s = (r * W + x) * 2
        _spi.write(mv[s:s + w * 2])
    _cs.value(1)


# ------------------------------------------------------------------ drawing primitives
def _ellipse(cx, cy, rx, ry, color):
    fb = _fb
    for dy in range(-ry, ry + 1):
        t = ry * ry - dy * dy
        if t < 0:
            continue
        half = int(rx * math.sqrt(t) / ry)
        fb.hline(cx - half, cy + dy, half * 2 + 1, color)


def _closed_eye(cx, cy, color, happy=True, half_w=14, sag=6, thick=3):
    fb = _fb
    top = thick // 2
    for dx in range(-half_w, half_w + 1):
        t = 1.0 - (dx / half_w) * (dx / half_w)
        off = int(sag * t + 0.5)
        if happy:
            y = cy - off
        else:
            y = cy + off
        fb.fill_rect(cx + dx, y - top, 1, thick, color)


def _star(cx, cy, r, color):
    fb = _fb
    fb.fill_rect(cx - r, cy, r * 2 + 1, 1, color)
    fb.fill_rect(cx - r + 2, cy - 1, r * 2 - 3, 3, color)
    fb.fill_rect(cx, cy - r, 1, r * 2 + 1, color)


def _note(x, y, color):
    fb = _fb
    _ellipse(x, y, 9, 7, color)
    fb.fill_rect(x + 7, y - 26, 4, 27, color)
    fb.fill_rect(x + 11, y - 26, 9, 4, color)
    fb.fill_rect(x + 11, y - 21, 7, 4, color)


def _text(s, x, y, color):
    fb = _fb
    glyphs = font16.GLYPHS
    cx = x
    for ch in s:
        bm = glyphs.get(ord(ch))
        if bm is None:
            cx += 16
            continue
        for row in range(16):
            v = (bm[row * 2] << 8) | bm[row * 2 + 1]
            if not v:
                continue
            col = 0
            while col < 16:
                if v & (0x8000 >> col):
                    start = col
                    while col < 16 and (v & (0x8000 >> col)):
                        col += 1
                    fb.hline(cx + start, y + row, col - start, color)
                else:
                    col += 1
        cx += 16


def _text_c(s, y, color):
    _text(s, (W - 16 * len(s)) // 2, y, color)


def _text_scaled(s, x, y, color, scale):
    fb = _fb
    glyphs = font16.GLYPHS
    cx = x
    for ch in s:
        bm = glyphs.get(ord(ch))
        if bm is None:
            cx += 16 * scale
            continue
        for row in range(16):
            v = (bm[row * 2] << 8) | bm[row * 2 + 1]
            if not v:
                continue
            col = 0
            while col < 16:
                if v & (0x8000 >> col):
                    start = col
                    while col < 16 and (v & (0x8000 >> col)):
                        col += 1
                    if scale == 1:
                        fb.hline(cx + start, y + row, col - start, color)
                    else:
                        fb.fill_rect(cx + start * scale, y + row * scale,
                                     (col - start) * scale, scale, color)
                else:
                    col += 1
        cx += 16 * scale


def _text_scaled_c(s, y, color, scale):
    _text_scaled(s, (W - 16 * scale * len(s)) // 2, y, color, scale)


def _thick_line(x0, y0, x1, y1, thick, color):
    fb = _fb
    n = max(abs(x1 - x0), abs(y1 - y0), 1)
    o = thick // 2
    for i in range(n + 1):
        x = x0 + (x1 - x0) * i // n
        y = y0 + (y1 - y0) * i // n
        fb.fill_rect(x - o, y - o, thick, thick, color)


def _mood_tier():
    if _w_mood < 0:
        return 1
    if _w_mood < 30:
        return 0
    if _w_mood >= 70:
        return 2
    return 1


def _face_mood(st):
    if st == "idle" and _idle_anim == "pout":
        return 0
    if st == "idle" and _idle_anim in ("happy", "hum"):
        return 2
    if st in ("tea", "birthday", "anniversary", "ledger"):
        return 2
    if st == "angry":
        return 0
    if st in ("idle", "listen", "think", "speak"):
        return _mood_tier()
    return 1


def _tiny(s, x, y, color, scale=2):
    fb = _fb
    cx = x
    gap = 2 if scale >= 2 else 1
    for ch in s:
        pat = _TINY.get(ch)
        if pat is None:
            cx += 3 * scale + gap
            continue
        cols = len(pat[0])
        for ry in range(len(pat)):
            row = pat[ry]
            for rx in range(cols):
                if row[rx] == "1":
                    fb.fill_rect(cx + rx * scale, y + ry * scale, scale, scale, color)
        cx += cols * scale + gap
    return cx


def _cloud(cx, cy, fill, edge):
    _ellipse(cx - 5, cy - 1, 8, 6, edge)
    _ellipse(cx + 4, cy - 2, 8, 7, edge)
    _ellipse(cx, cy + 4, 13, 6, edge)
    _ellipse(cx - 5, cy - 1, 7, 5, fill)
    _ellipse(cx + 4, cy - 2, 7, 6, fill)
    _ellipse(cx, cy + 4, 12, 5, fill)


def _draw_weather_icon(cat):
    fb = _fb
    cx, cy = 220, 40
    if cat == "sun":
        _ellipse(cx, cy, 6, 6, C_SUN)
        _ellipse(cx - 2, cy - 2, 2, 2, C_SUN_HL)
        for dx, dy in ((0, -10), (0, 10), (-10, 0), (10, 0),
                       (-7, -7), (7, -7), (-7, 7), (7, 7)):
            fb.fill_rect(cx + dx - 1, cy + dy - 1, 3, 3, C_SUN_RAY)
    elif cat == "cloud":
        _cloud(cx, cy, C_CLOUD, C_CLOUD_ED)
    elif cat == "rain":
        _cloud(cx, cy - 3, C_CLOUD, C_CLOUD_ED)
        for dx in (-8, 0, 8):
            fb.fill_rect(cx + dx - 1, cy + 7, 2, 3, C_RAIN)
            fb.fill_rect(cx + dx - 2, cy + 10, 2, 2, C_RAIN)
    elif cat == "snow":
        _cloud(cx, cy - 3, C_CLOUD, C_CLOUD_ED)
        for dx, yy in ((-8, 7), (0, 9), (8, 7)):
            fb.fill_rect(cx + dx - 1, cy + yy, 3, 3, C_SNOW)


def _coin(cx, cy):
    _ellipse(cx, cy, 5, 5, C_COIN_ED)
    _ellipse(cx, cy, 4, 4, C_COIN)
    _fb.fill_rect(cx - 1, cy - 1, 3, 3, C_COIN_ED)
    _fb.fill_rect(cx - 3, cy - 3, 2, 2, C_COIN_HL)


def _draw_mood_bar():
    fb = _fb
    for ry in range(len(_HEART)):
        row = _HEART[ry]
        for rx in range(len(row)):
            if row[rx] == "X":
                fb.fill_rect(191 + rx, 55 + ry, 1, 1, C_HEART)
    fb.fill_rect(203, 55, 36, 8, C_TRACK)
    fb.fill_rect(203, 55, 36, 1, C_TRACK_ED)
    fb.fill_rect(203, 62, 36, 1, C_TRACK_ED)
    fb.fill_rect(203, 55, 1, 8, C_TRACK_ED)
    fb.fill_rect(238, 55, 1, 8, C_TRACK_ED)
    inner = 34 * _w_mood // 100
    if inner > 0:
        col = C_MOOD_LO if _w_mood < 30 else (C_MOOD_MID if _w_mood < 70 else C_MOOD_HI)
        fb.fill_rect(204, 57, inner, 4, col)


def _draw_widgets_all(textc):
    if _w_clock:
        _tiny(_w_clock, 6, 26, textc, 3)
    if _w_today != "":
        _coin(11, 49)
        _tiny(_w_today, 20, 44, textc, 2)
    if _w_weather:
        _draw_weather_icon(_w_weather)
    if _w_mood >= 0:
        _draw_mood_bar()


# ------------------------------------------------------------------ portrait (千问大小姐)
def _draw_hair_back(P):
    hd = P["hair_d"]
    hm = P["hair_m"]
    _ellipse(120, 108, 80, 80, hd)          # halo behind head
    _ellipse(40, 150, 26, 56, hd)           # long falls both sides
    _ellipse(200, 150, 26, 56, hd)
    _ellipse(20, 170, 10, 16, hd)
    _ellipse(220, 170, 10, 16, hd)
    _ellipse(28, 196, 20, 30, hd)
    _ellipse(212, 196, 20, 30, hd)
    _ellipse(50, 206, 26, 24, hd)
    _ellipse(190, 206, 26, 24, hd)
    _ellipse(34, 218, 14, 14, hd)
    _ellipse(206, 218, 14, 14, hd)
    # lighter inner strands
    _ellipse(44, 154, 8, 40, hm)
    _ellipse(196, 154, 8, 40, hm)
    _ellipse(46, 204, 8, 15, hm)
    _ellipse(194, 204, 8, 15, hm)


def _draw_body(P):
    fb = _fb
    # neck
    fb.fill_rect(111, 148, 18, 28, P["skin_sh"])
    # white dress shoulders + puff sleeves
    _ellipse(120, 204, 64, 38, P["white_edge"])
    _ellipse(58, 206, 30, 28, P["white_edge"])
    _ellipse(182, 206, 30, 28, P["white_edge"])
    _ellipse(120, 203, 61, 36, P["white"])
    _ellipse(58, 205, 27, 26, P["white"])
    _ellipse(182, 205, 27, 26, P["white"])
    fb.fill_rect(42, 200, 2, 16, P["white_edge"])
    fb.fill_rect(196, 200, 2, 16, P["white_edge"])
    # mandarin collar
    _ellipse(106, 177, 16, 12, P["white_edge"])
    _ellipse(134, 177, 16, 12, P["white_edge"])
    _ellipse(106, 176, 14, 10, P["white"])
    _ellipse(134, 176, 14, 10, P["white"])
    fb.fill_rect(96, 170, 17, 2, P["blue"])
    fb.fill_rect(127, 170, 17, 2, P["blue"])
    # center placket + gem buttons
    fb.fill_rect(115, 184, 10, 30, P["white"])
    fb.fill_rect(115, 184, 1, 30, P["white_edge"])
    fb.fill_rect(124, 184, 1, 30, P["white_edge"])
    for by in (187, 198):
        _ellipse(120, by, 4, 4, P["white_edge"])
        _ellipse(120, by, 3, 3, P["gem"])
        _ellipse(119, by - 1, 1, 1, P["gem_lt"])
    # gem brooch at throat
    _ellipse(120, 171, 6, 6, P["white_edge"])
    _ellipse(120, 171, 4, 4, P["gem"])
    _ellipse(119, 170, 2, 2, P["gem_lt"])


def _draw_face(st, P):
    fb = _fb
    # ear on viewer-right
    _ellipse(170, 123, 8, 11, P["skin_edge"])
    _ellipse(170, 123, 6, 9, P["skin"])
    # face outline then skin (union of 3 ellipses -> tapered chin)
    _ellipse(120, 112, 49, 48, P["skin_edge"])
    _ellipse(120, 136, 38, 26, P["skin_edge"])
    _ellipse(120, 148, 22, 15, P["skin_edge"])
    _ellipse(120, 112, 47, 46, P["skin"])
    _ellipse(120, 136, 36, 24, P["skin"])
    _ellipse(120, 148, 20, 13, P["skin"])
    # blush + tiny nose (size follows mood; sulking hides blush)
    tier = _face_mood(st)
    if st == "idle" and _idle_anim == "pout":
        _ellipse(84, 133, 13, 10, P["skin_edge"])
        _ellipse(84, 133, 11, 8, P["skin"])
        _ellipse(156, 133, 13, 10, P["skin_edge"])
        _ellipse(156, 133, 11, 8, P["skin"])
    elif st == "idle" and _idle_anim == "shy":
        _ellipse(89, 134, 12, 6, P["blush"])
        _ellipse(151, 134, 12, 6, P["blush"])
        for bx in (82, 89, 96, 144, 151, 158):
            fb.fill_rect(bx, 131, 2, 5, P["skin_edge"])
    elif tier == 2:
        _ellipse(89, 134, 10, 5, P["blush"])
        _ellipse(151, 134, 10, 5, P["blush"])
    elif tier == 1:
        _ellipse(89, 134, 8, 4, P["blush"])
        _ellipse(151, 134, 8, 4, P["blush"])
    fb.fill_rect(120, 135, 2, 2, P["skin_edge"])


def _draw_eyes(st, P):
    ey = 118
    lx, rx = 98, 142
    lash = P["lash"]
    if st == "sleep":
        _closed_eye(lx, ey + 3, lash, happy=False, half_w=14, sag=6, thick=3)
        _closed_eye(rx, ey + 3, lash, happy=False, half_w=14, sag=6, thick=3)
        return
    if st == "song":
        _closed_eye(lx, ey, lash, happy=True, half_w=14, sag=7, thick=3)
        _closed_eye(rx, ey, lash, happy=True, half_w=14, sag=7, thick=3)
        return
    if st == "idle" and _blink:
        _closed_eye(lx, ey + 1, lash, happy=False, half_w=14, sag=4, thick=3)
        _closed_eye(rx, ey + 1, lash, happy=False, half_w=14, sag=4, thick=3)
        return
    if st == "idle" and _idle_anim:
        a = _idle_anim
        if a in ("happy", "hum"):
            sag = 7 if a == "happy" else 6
            _closed_eye(lx, ey, lash, happy=True, half_w=14, sag=sag, thick=3)
            _closed_eye(rx, ey, lash, happy=True, half_w=14, sag=sag, thick=3)
            return
        if a == "sleepy":
            _closed_eye(lx, ey + 2, lash, happy=False, half_w=14, sag=3, thick=3)
            _closed_eye(rx, ey + 2, lash, happy=False, half_w=14, sag=3, thick=3)
            return
    # brows (angry slanted brows when sulking, raised happy brows when pleased)
    tier = _face_mood(st)
    if tier == 0:
        _thick_line(110, ey - 15, 86, ey - 21, 3, P["hair_d"])
        _thick_line(130, ey - 15, 154, ey - 21, 3, P["hair_d"])
    elif tier == 2:
        _closed_eye(lx, ey - 21, P["hair_d"], happy=True, half_w=10, sag=3, thick=2)
        _closed_eye(rx, ey - 21, P["hair_d"], happy=True, half_w=10, sag=3, thick=2)
    else:
        _closed_eye(lx, ey - 19, P["hair_d"], happy=True, half_w=10, sag=2, thick=2)
        _closed_eye(rx, ey - 19, P["hair_d"], happy=True, half_w=10, sag=2, thick=2)
    if st == "think":
        ox, oy = -4, -5
    elif st == "connect":
        ox, oy = -3, 3
    elif st == "listen":
        ox, oy = 0, -1
    elif st == "speak":
        ox, oy = 0, 1
    elif st == "idle":
        ox, oy = _glance, 0
        if _idle_anim == "shy":
            ox, oy = -5, 2
    else:
        ox, oy = 0, 0
    for ex in (lx, rx):
        _ellipse(ex, ey, 15, 16, P["white"])
        _ellipse(ex + ox, ey + oy, 11, 13, P["iris_d"])
        _ellipse(ex + ox, ey + oy, 9, 11, P["iris"])
        _ellipse(ex + ox, ey + oy + 4, 7, 6, P["iris_lt"])
        _ellipse(ex + ox, ey + oy, 4, 6, P["pupil"])
        _ellipse(ex + ox - 4, ey + oy - 5, 3, 3, P["white"])
        _ellipse(ex + ox + 4, ey + oy + 5, 2, 2, P["white"])
        _closed_eye(ex, ey - 12, lash, happy=True, half_w=16, sag=4, thick=4)
    _ellipse(lx - 14, ey - 4, 4, 2, lash)
    _ellipse(rx + 14, ey - 4, 4, 2, lash)


def _draw_mouth(st, P):
    fb = _fb
    mc = P["mouth"]
    if st == "speak":
        if _mouth_open:
            _ellipse(120, 147, 8, 7, mc)
            _ellipse(120, 150, 5, 4, P["tongue"])
        else:
            _ellipse(120, 148, 6, 3, mc)
    elif st == "song":
        _ellipse(120, 146, 9, 7, mc)
        _ellipse(120, 149, 6, 4, P["tongue"])
    elif st == "sleep":
        _ellipse(120, 148, 4, 3, mc)
    elif st == "listen":
        _ellipse(120, 147, 4, 5, mc)
    elif st == "think":
        fb.fill_rect(115, 147, 10, 3, mc)
    elif st == "connect":
        fb.fill_rect(114, 148, 12, 2, mc)
    else:
        if st == "idle" and _idle_anim:
            a = _idle_anim
            if a == "happy":
                _ellipse(120, 146, 9, 7, mc)
                _ellipse(120, 149, 6, 4, P["tongue"])
                return
            if a == "hum":
                _ellipse(120, 146, 4, 4, mc)
                return
            if a == "sleepy":
                _ellipse(120, 147, 4, 5, mc)
                return
            if a == "pout":
                _closed_eye(120, 147, mc, happy=True, half_w=6, sag=3, thick=2)
                return
            if a == "shy":
                _closed_eye(114, 146, mc, happy=False, half_w=4, sag=2, thick=2)
                _closed_eye(126, 146, mc, happy=False, half_w=4, sag=2, thick=2)
                return
        tier = _face_mood(st)
        if tier == 2:
            _closed_eye(120, 143, mc, happy=False, half_w=9, sag=5, thick=2)
        elif tier == 0:
            _closed_eye(120, 147, mc, happy=True, half_w=6, sag=3, thick=2)
        else:
            _closed_eye(120, 144, mc, happy=False, half_w=7, sag=4, thick=2)


def _draw_hair_front(P):
    hm = P["hair_m"]
    hl = P["hair_l"]
    # crown + fringe
    _ellipse(120, 64, 63, 30, hm)
    _ellipse(120, 74, 58, 24, hm)
    _ellipse(82, 88, 10, 12, hm)
    _ellipse(104, 89, 7, 10, hm)
    _ellipse(120, 94, 6, 9, hm)
    _ellipse(136, 89, 7, 10, hm)
    _ellipse(158, 88, 10, 12, hm)
    # glossy highlight band
    _ellipse(98, 56, 24, 7, hl)
    _ellipse(140, 59, 18, 6, hl)
    _ellipse(80, 80, 3, 9, hl)
    _ellipse(160, 80, 3, 9, hl)
    # viewer-left wavy side lock framing the cheek
    _ellipse(68, 106, 14, 34, hm)
    _ellipse(72, 144, 11, 22, hm)
    _ellipse(70, 166, 8, 14, hm)
    _ellipse(66, 182, 6, 9, hm)
    _ellipse(64, 112, 3, 22, hl)
    # viewer-right outer lock behind the ear / over the shoulder
    _ellipse(187, 152, 10, 30, hm)
    _ellipse(191, 178, 8, 16, hm)
    _ellipse(190, 156, 3, 20, hl)


def _draw_beret(P):
    # tilted navy beret: shadow band + dome + highlights
    _ellipse(128, 48, 66, 16, P["hat_d"])
    _ellipse(124, 34, 60, 22, P["hat_m"])
    _ellipse(92, 42, 26, 16, P["hat_m"])
    _ellipse(104, 24, 26, 7, P["hat_hl"])
    _ellipse(132, 20, 24, 5, P["hat_hl"])
    # fluffy white trim along the right rim
    pts = []
    for i in range(8):
        a = (-84 + i * 15) * 0.0174533
        pts.append((128 + int(58 * math.cos(a)), 40 + int(22 * math.sin(a))))
    for px, py in pts:
        _ellipse(px, py, 10, 10, P["white_edge"])
    for px, py in pts:
        _ellipse(px, py, 8, 8, P["white"])
    # round blue emblem on the front-left of the beret
    _ellipse(86, 44, 15, 15, P["white_edge"])
    _ellipse(86, 44, 14, 14, P["white"])
    _ellipse(86, 44, 11, 11, P["gem"])
    _ellipse(86, 39, 3, 4, P["white"])
    _ellipse(86, 49, 3, 4, P["white"])
    _ellipse(81, 44, 4, 3, P["white"])
    _ellipse(91, 44, 4, 3, P["white"])
    _ellipse(86, 44, 2, 2, P["white"])
    _ellipse(82, 40, 2, 2, P["gem_lt"])


def _draw_bow(P):
    fb = _fb
    # ribbon tails
    _ellipse(52, 102, 8, 15, P["white_edge"])
    _ellipse(72, 104, 8, 15, P["white_edge"])
    _ellipse(52, 101, 6, 13, P["white"])
    _ellipse(72, 103, 6, 13, P["white"])
    # loops
    _ellipse(43, 80, 16, 11, P["white_edge"])
    _ellipse(80, 82, 15, 10, P["white_edge"])
    _ellipse(43, 80, 14, 9, P["white"])
    _ellipse(80, 82, 13, 8, P["white"])
    _ellipse(48, 80, 6, 4, P["white_edge"])
    _ellipse(76, 82, 5, 3, P["white_edge"])
    # knot with blue gem
    _ellipse(61, 84, 9, 9, P["white_edge"])
    _ellipse(61, 84, 7, 7, P["white"])
    _ellipse(61, 84, 5, 5, P["gem"])
    _ellipse(59, 82, 2, 2, P["gem_lt"])
    # chain + blue-violet tassel
    fb.fill_rect(60, 92, 2, 14, P["blue_lt"])
    _ellipse(61, 107, 5, 5, P["gem"])
    _ellipse(60, 123, 5, 13, P["blue"])
    fb.fill_rect(56, 113, 8, 2, P["blue_lt"])
    fb.fill_rect(58, 120, 2, 12, P["blue_lt"])


def _draw_braid(P):
    hm = P["hair_m"]
    hl = P["hair_l"]
    hd = P["hair_d"]
    segs = [(172, 143, hm), (176, 152, hl), (171, 161, hm), (177, 170, hl),
            (172, 179, hm), (178, 188, hl), (174, 197, hm)]
    # soft shadow behind each lobe
    for x, y, c in segs:
        _ellipse(x + 1, y + 1, 11, 10, hd)
    for x, y, c in segs:
        _ellipse(x, y, 9, 8, c)
    # tail tuft, tie, highlight
    _ellipse(176, 207, 5, 8, hm)
    _ellipse(175, 200, 6, 4, P["blue"])
    _ellipse(175, 205, 2, 5, P["blue_lt"])


def _draw_tea():
    """Boba milk tea cup handed over on the left side (辛苦啦 / 奶茶)."""
    fb = _fb
    cx, top, bot, tw, bw = 33, 170, 202, 28, 20
    n = bot - top
    for y in range(top, bot + 1):
        hw = tw // 2 + (bw - tw) * (y - top) // n
        fb.fill_rect(cx - hw, y, hw * 2, 1, C_CUP_TEA)
        fb.fill_rect(cx - hw, y, 2, 1, C_CUP_TEA_D)
        fb.fill_rect(cx + hw - 2, y, 2, 1, C_CUP_TEA_D)
    fb.hline(cx - bw // 2, bot, bw, C_CUP_TEA_D)
    # highlight stripe on the tea
    fb.fill_rect(cx - 7, top + 4, 2, 20, C_CUP_LID)
    # sealed lid + dome
    fb.fill_rect(cx - 15, top - 5, 30, 6, C_CUP_LID)
    fb.hline(cx - 15, top - 5, 30, C_CUP_LID_ED)
    fb.hline(cx - 15, top, 30, C_CUP_LID_ED)
    # straw poking out top-right
    for i in range(14):
        fb.fill_rect(cx + 1 + i // 3, top - 19 + i, 3, 1, C_CUP_STRAW)
    # tapioca pearls at the bottom
    for px, py in ((26, 197), (33, 197), (40, 197), (29, 191), (37, 191), (33, 185)):
        _ellipse(px, py, 2, 2, C_PEARL)
    # little steam wisps over the lid
    fb.fill_rect(cx - 12, top - 12, 2, 5, C_STEAM)
    fb.fill_rect(cx - 10, top - 15, 2, 4, C_STEAM)
    fb.fill_rect(cx - 20, top - 9, 2, 4, C_STEAM)


def _draw_anger():
    """Comic anger vein bursting at the upper-right of her head."""
    cx, cy = 200, 90
    for dx, dy in ((-1, -1), (-1, 1), (1, -1), (1, 1)):
        _thick_line(cx + dx * 11, cy + dy * 11, cx + dx * 5, cy + dy * 5, 3, C_ANGER)
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        _thick_line(cx + dx * 14, cy + dy * 14, cx + dx * 10, cy + dy * 10, 2, C_ANGER)


def _tiny_z(x, y, s, color):
    fb = _fb
    fb.fill_rect(x, y, 5 * s, s, color)
    for i in range(5):
        fb.fill_rect(x + (4 - i) * s, y + i * s, s, s, color)
    fb.fill_rect(x, y + 4 * s, 5 * s, s, color)


def _draw_idle_decor(a):
    fb = _fb
    if a == "hum":
        _note(214, 112, C_IDLE_NOTE)
        fb.fill_rect(200, 88, 4, 4, C_IDLE_NOTE)
        fb.fill_rect(206, 79, 3, 3, C_IDLE_NOTE)
    elif a == "happy":
        _star(26, 96, 4, C_IDLE_NOTE)
        _star(210, 84, 4, C_IDLE_NOTE)
        _star(200, 104, 2, C_IDLE_NOTE)
    elif a == "shy":
        _draw_heart_at(22, 86, 1, C_HEART2)
        _draw_heart_at(206, 80, 1, C_HEART2)
    elif a == "sleepy":
        _tiny_z(198, 74, 2, C_IDLE_Z)
        _tiny_z(212, 64, 1, C_IDLE_Z)


def _rrect(x, y, w, h, r, color):
    fb = _fb
    fb.fill_rect(x + r, y, w - 2 * r, h, color)
    fb.fill_rect(x, y + r, w, h - 2 * r, color)
    for cx, cy in ((x + r, y + r), (x + w - r - 1, y + r),
                   (x + r, y + h - r - 1), (x + w - r - 1, y + h - r - 1)):
        _ellipse(cx, cy, r, r, color)


def _draw_heart_at(x, y, scale, color):
    fb = _fb
    for ry, row in enumerate(_HEART):
        for rx, ch in enumerate(row):
            if ch == "X":
                fb.fill_rect(x + rx * scale, y + ry * scale, scale, scale, color)


def _icon_water(cx, cy):
    fb = _fb
    top, bot = cy - 10, cy + 12
    n = bot - top
    for y in range(top, bot + 1):
        hw = 16 - 4 * (y - top) // n
        col = C_WATER_LT if y < top + 8 else C_WATER
        fb.fill_rect(cx - hw, y, hw * 2, 1, col)
        fb.fill_rect(cx - hw, y, 2, 1, C_WATER)
        fb.fill_rect(cx + hw - 2, y, 2, 1, C_WATER)
    fb.fill_rect(cx - 15, top, 30, 2, C_WATER)
    fb.fill_rect(cx - 12, top + 8, 11, 1, C_BUBBLE_BG)
    fb.fill_rect(cx + 1, top + 8, 9, 1, C_BUBBLE_BG)
    _ellipse(cx - 5, cy + 5, 2, 2, C_BUBBLE_BG)
    _ellipse(cx + 6, cy + 1, 2, 3, C_BUBBLE_BG)


def _icon_med(cx, cy, acc):
    fb = _fb
    _rrect(cx - 8, cy - 14, 16, 6, 2, C_MED_RED)
    fb.fill_rect(cx - 6, cy - 9, 12, 3, C_MED_RED)
    _rrect(cx - 13, cy - 6, 26, 22, 4, acc)
    _rrect(cx - 11, cy - 4, 22, 18, 3, C_BUBBLE_BG)
    fb.fill_rect(cx - 2, cy - 1, 4, 12, C_MED_RED)
    fb.fill_rect(cx - 6, cy + 3, 12, 4, C_MED_RED)


def _icon_cake(cx, cy):
    fb = _fb
    fb.fill_rect(cx - 20, cy + 14, 40, 2, C_PLATE)
    _rrect(cx - 17, cy + 2, 34, 12, 3, C_CAKE)
    _rrect(cx - 17, cy - 2, 34, 8, 4, C_CAKE_TOP)
    for dx in (-13, -4, 5, 14):
        fb.fill_rect(cx + dx - 1, cy + 3, 3, 4, C_CAKE_TOP)
    for dx in (-10, 0, 10):
        _ellipse(cx + dx, cy + 9, 2, 2, C_CAKE_DOT)
    for dx in (-10, 0, 10):
        fb.fill_rect(cx + dx - 1, cy - 13, 3, 11, C_BUBBLE_BG)
        fb.fill_rect(cx + dx - 1, cy - 13, 1, 11, C_CAKE_DOT)
        _ellipse(cx + dx, cy - 17, 2, 3, C_FLAME)
        fb.fill_rect(cx + dx, cy - 17, 1, 3, C_FLAME_IN)


def _icon_calendar(cx, cy, acc):
    fb = _fb
    x, y, w, h = cx - 16, cy - 13, 32, 27
    fb.fill_rect(x + 7, y - 3, 3, 8, acc)
    fb.fill_rect(x + w - 10, y - 3, 3, 8, acc)
    _rrect(x, y, w, h, 4, acc)
    _rrect(x + 2, y + 8, w - 4, h - 10, 2, C_BUBBLE_BG)
    for dx in (-6, 0, 6):
        fb.fill_rect(cx + dx - 1, y + 3, 3, 2, C_BUBBLE_BG)
    _thick_line(x + 8, y + 17, x + 13, y + 22, 3, acc)
    _thick_line(x + 13, y + 22, x + 23, y + 12, 3, acc)


def _icon_notebook(cx, cy, acc):
    fb = _fb
    x, y, w, h = cx - 21, cy - 14, 34, 28
    for dx in (8, 17, 26):
        fb.fill_rect(x + dx, y - 3, 3, 7, C_NOTEBOOK_RING)
    _rrect(x, y, w, h, 4, acc)
    fb.fill_rect(x + 2, y + 4, 4, h - 8, C_NOTEBOOK_D)
    _rrect(x + 8, y + 3, w - 11, h - 6, 2, C_BUBBLE_BG)
    fb.fill_rect(x + 12, y + 7, 13, 1, C_NOTEBOOK_LINE)
    fb.fill_rect(x + 12, y + 11, 10, 1, C_NOTEBOOK_LINE)
    _thick_line(x + 13, y + 18, x + 17, y + 22, 2, acc)
    _thick_line(x + 17, y + 22, x + 26, y + 13, 2, acc)
    _thick_line(cx + 16, cy + 11, cx + 26, cy - 3, 5, C_PENCIL)
    _thick_line(cx + 26, cy - 3, cx + 29, cy - 8, 3, C_PENCIL_TIP)
    _thick_line(cx + 14, cy + 14, cx + 16, cy + 11, 5, C_HEART2)


def _draw_reminder_bubble(st):
    """Toast speech bubble floating over the beret for care/schedule/ledger toasts."""
    fb = _fb
    _, acc_rgb, _, _ = _STYLES.get(st, _STYLES["schedule"])
    acc = _col(*acc_rgb)
    bx, by, bw, bh, r = 68, 22, 104, 46, 14
    cx, cy = bx + bw // 2, by + bh // 2
    tip_x, tips = cx, 78
    base_y = by + bh - 2
    th = tips - base_y
    for i in range(th + 1):
        half = 11 - 11 * i // th
        fb.hline(tip_x - half, base_y + i, half * 2 + 1, acc)
    for i in range(th):
        half = 8 - 8 * i // th
        fb.hline(tip_x - half, base_y + i, half * 2 + 1, C_BUBBLE_BG)
    _rrect(bx, by, bw, bh, r, acc)
    _rrect(bx + 2, by + 2, bw - 4, bh - 4, r - 2, C_BUBBLE_BG)
    if st == "water":
        _icon_water(cx, cy)
    elif st == "med":
        _icon_med(cx, cy, acc)
    elif st == "birthday":
        _icon_cake(cx, cy)
    elif st == "anniversary":
        _draw_heart_at(cx - 17, cy - 9, 2, acc)
        _draw_heart_at(cx + 5, cy + 1, 1, C_HEART2)
        _star(cx + 16, cy - 12, 2, acc)
    elif st == "ledger":
        _icon_notebook(cx, cy, acc)
    else:
        _icon_calendar(cx, cy, acc)


def _draw_portrait(st, P):
    _draw_hair_back(P)
    _draw_body(P)
    _draw_face(st, P)
    _draw_eyes(st, P)
    _draw_mouth(st, P)
    _draw_hair_front(P)
    _draw_beret(P)
    _draw_bow(P)
    _draw_braid(P)
    # dangling earring in front of the braid
    fb = _fb
    fb.fill_rect(170, 132, 1, 4, P["gem_lt"])
    _star(170, 140, 4, P["gem"])
    _ellipse(170, 140, 2, 3, P["gem_lt"])
    if st == "tea":
        _draw_tea()
    elif st == "angry" or (st == "idle" and _idle_anim == "pout"):
        _draw_anger()
    elif st == "idle" and _idle_anim:
        _draw_idle_decor(_idle_anim)


def _draw_special_image(img):
    fb = _fb
    fb.fill(_col(*img.BG))
    ink = _col(*img.INK)
    rows = img.ROWS
    i = 0
    for y in range(img.H):
        n = rows[i]
        i += 1
        for _ in range(n):
            fb.fill_rect(rows[i], y, rows[i + 1], 1, ink)
            i += 2


def _draw_setup():
    fb = _fb
    fb.fill(_col(18, 24, 54))
    if not _setup_info:
        return
    ap_ssid, ap_pass, pin, ip = _setup_info
    acc = _col(255, 214, 102)
    fg = _col(245, 247, 255)
    hi = _col(255, 196, 220)
    _text_c("小千千 WiFi", 4, hi)

    _text("AP", 10, 28, acc)
    parts = []
    s = str(ap_ssid)
    while s and len(parts) < 2:
        parts.append(s[:13])
        s = s[13:]
    if parts:
        _text(parts[0], 16, 46, fg)
    if len(parts) > 1:
        _text(parts[1], 16, 62, fg)

    _text("PASS", 10, 82, acc)
    p = str(ap_pass)
    if len(p) > 14:
        p = p[:14]
    _text_c(p, 100, fg)

    _text("PIN", 10, 124, acc)
    pin = str(pin)
    sc = 2 if len(pin) <= 7 else 1
    _text_scaled_c(pin, 142, hi, sc)

    _text("URL", 10, 180, acc)
    _text_c(str(ip), 198, fg)


def _draw():
    st = _state
    if st == "setup":
        _draw_setup()
        return
    if st in _SPECIAL_IMAGES:
        _draw_special_image(_SPECIAL_IMAGES[st])
        return
    bg_rgb, acc_rgb, label, text_rgb = _STYLES.get(st, _STYLES["idle"])
    bg = _col(*bg_rgb)
    textc = _col(*text_rgb)
    fb = _fb
    fb.fill(bg)

    if st == "sleep":
        _star(216, 68, 4, C_STAR)
        _star(224, 102, 3, C_STAR)
        _star(20, 62, 4, C_STAR)
        P = _PAL_SLEEP
    elif st == "connect":
        P = _PAL_CONNECT
    else:
        P = _PAL_NORMAL

    _draw_portrait(st, P)
    if st in _BUBBLE_STATES:
        _draw_reminder_bubble(st)

    if st == "song":
        _note(32, 82, C_NOTE)
        _note(208, 92, C_NOTE)
        name = _song_name or "放歌中"
        if len(name) > 13:
            name = name[:12] + "."
        _text_c(name, 200, textc)
        bar_x, bar_y, bar_w, bar_h = 44, 220, 152, 8
        fb.fill_rect(bar_x, bar_y, bar_w, bar_h, C_BAR_BG)
        if _total > 0:
            frac = _pos * bar_w // _total
            if frac < 0:
                frac = 0
            elif frac > bar_w:
                frac = bar_w
            if frac > 0:
                fb.fill_rect(bar_x, bar_y, frac, bar_h, C_BAR_FG)
    else:
        _text_c(label, 208, textc)

    if st == "sleep":
        _text("Zzz", 14, 36, C_ZZZ)

    # title
    _text("小千千", 8, 6, textc)

    # desk lamp indicator (top-right)
    lamp_col = C_LAMP_ON if _lamp else C_LAMP_OFF
    if st == "sleep":
        lamp_col = _col(150, 154, 196) if _lamp else _col(64, 68, 110)
        base_col = _col(112, 116, 160)
    else:
        base_col = C_LAMP_BASE
    fb.fill_rect(214, 21, 9, 4, base_col)
    _ellipse(218, 15, 8, 8, lamp_col)

    if st in _W_VIEW:
        _draw_widgets_all(textc)


# ------------------------------------------------------------------ public API
def show(state):
    global _state, _blink, _last_blink, _mouth_open, _mouth_t
    global _glance, _glance_until, _next_glance, _state_t, _idle_anim, _next_anim
    if not _ready:
        return
    if state == _state:
        return
    _state = state
    now = time.ticks_ms()
    _state_t = now
    _idle_anim = None
    _next_anim = time.ticks_add(now, 7000)
    _set_bl(_BL_FULL)
    _blink = False
    _last_blink = now
    _mouth_open = False
    _mouth_t = now
    _glance = 0
    _glance_until = now
    _next_glance = time.ticks_add(now, 5000)
    _draw()
    _flush()


def show_setup(ap_ssid, ap_pass, pin, ip):
    """Show SoftAP setup credentials while the provisioning portal is active."""
    global _state, _state_t, _setup_info, _idle_anim
    _setup_info = (str(ap_ssid), str(ap_pass), str(pin), str(ip))
    if not _ready:
        return
    _state = "setup"
    _state_t = time.ticks_ms()
    _idle_anim = None
    _set_bl(_BL_FULL)
    _draw()
    _flush()


def show_song(name, total=0):
    global _song_name, _pos, _total, _state, _blink, _mouth_open
    global _state_t, _idle_anim
    _song_name = name or ""
    _pos = 0
    _total = total
    if _ready:
        _state = "song"
        _state_t = time.ticks_ms()
        _idle_anim = None
        _set_bl(_BL_FULL)
        _blink = False
        _mouth_open = False
        _draw()
        _flush()


def set_progress(pos, total):
    global _pos, _total
    _pos = pos
    _total = total
    if _ready and _state == "song":
        _draw()
        _flush()


def set_lamp(on):
    global _lamp
    _lamp = 1 if on else 0


def set_widgets(clock=None, weather=None, today=None, mood=None):
    """Update HUD widgets from brain /cmd payload; partial redraw only changed regions."""
    global _w_clock, _w_weather, _w_today, _w_mood
    changed = []
    old_tier = _mood_tier()
    if clock is not None:
        clock = str(clock)[:5]
        if clock != _w_clock:
            _w_clock = clock
            changed.append("clock")
    if weather is not None:
        weather = str(weather)
        if weather != _w_weather:
            _w_weather = weather
            changed.append("weather")
    if today is not None:
        try:
            tv = int(round(float(today)))
        except Exception:
            tv = 0
        ts = "999+" if tv >= 1000 else str(tv)
        if ts != _w_today:
            _w_today = ts
            changed.append("today")
    if mood is not None:
        try:
            mv = max(0, min(100, int(mood)))
        except Exception:
            mv = 0
        if mv != _w_mood:
            _w_mood = mv
            changed.append("mood")
    if not changed or not _ready or _state not in _W_VIEW:
        return
    if "mood" in changed and old_tier != _mood_tier():
        _draw()
        _flush()
        return
    textc = _col(*_STYLES.get(_state, _STYLES["idle"])[3])
    bg = _col(*_STYLES.get(_state, _STYLES["idle"])[0])
    for k in changed:
        rect = _W_RECTS[k]
        _fb.fill_rect(rect[0], rect[1], rect[2], rect[3], bg)
        if k == "clock" and _w_clock:
            _tiny(_w_clock, 6, 26, textc, 3)
        elif k == "today" and _w_today != "":
            _coin(11, 49)
            _tiny(_w_today, 20, 44, textc, 2)
        elif k == "weather" and _w_weather:
            _draw_weather_icon(_w_weather)
        elif k == "mood" and _w_mood >= 0:
            _draw_mood_bar()
        _flush_rect(*rect)


def speak_step():
    """Lip-flap animation while TTS audio plays; call from the playback loop."""
    global _mouth_open, _mouth_t
    if not _ready or (_state not in ("speak", "tea", "angry", "water", "med", "birthday", "anniversary", "schedule", "ledger")):
        return
    now = time.ticks_ms()
    if time.ticks_diff(now, _mouth_t) < 150:
        return
    _mouth_t = now
    _mouth_open = not _mouth_open
    mx, my, mw, mh = 106, 138, 28, 18
    _fb.fill_rect(mx, my, mw, mh, _PAL_NORMAL["skin"])
    _draw_mouth("speak", _PAL_NORMAL)
    _flush_rect(mx, my, mw, mh)


def _pick_idle_anim(now):
    global _last_anim
    tier = _mood_tier()
    if tier == 0:
        pool = ("pout", "sleepy", "pout", "sleepy", "hum")
    elif tier == 2:
        pool = ("happy", "hum", "shy", "happy", "hum")
    else:
        pool = ("hum", "shy", "happy", "sleepy", "pout")
    i = (now >> 4) % len(pool)
    a = pool[i]
    if a == _last_anim:
        a = pool[(i + 1) % len(pool)]
    _last_anim = a
    return a


def tick():
    """Idle life (blink / glance / mini expression) + backlight auto-dim."""
    global _blink, _blink_t0, _last_blink
    global _glance, _glance_until, _next_glance
    global _idle_anim, _idle_anim_t0, _idle_anim_until, _next_anim
    if not _ready:
        return
    now = time.ticks_ms()
    if _state == "sleep":
        if _bl_level != _BL_SLEEP and time.ticks_diff(now, _state_t) >= _SLEEP_DIM_MS:
            _set_bl(_BL_SLEEP)
        return
    if _state != "idle":
        return
    if _bl_level != _BL_DIM and time.ticks_diff(now, _state_t) >= _IDLE_DIM_MS:
        _set_bl(_BL_DIM)
    if _idle_anim:
        if time.ticks_diff(now, _idle_anim_until) >= 0:
            _idle_anim = None
            _draw()
            _flush()
        return
    if _blink:
        if time.ticks_diff(now, _blink_t0) >= 120:
            _blink = False
            _last_blink = now
            _draw()
            _flush()
    elif time.ticks_diff(now, _last_blink) >= 3400:
        _blink = True
        _blink_t0 = now
        _draw()
        _flush()
    elif _glance:
        if time.ticks_diff(now, _glance_until) >= 0:
            _glance = 0
            _draw()
            _flush()
    elif time.ticks_diff(now, _next_glance) >= 0:
        _glance = 4 if (now >> 1) & 1 else -4
        _glance_until = time.ticks_add(now, 900)
        _next_glance = time.ticks_add(now, 6000)
        _draw()
        _flush()
    elif time.ticks_diff(now, _next_anim) >= 0:
        _blink = False
        _glance = 0
        _idle_anim = _pick_idle_anim(now)
        _idle_anim_t0 = now
        _idle_anim_until = time.ticks_add(now, 1800)
        _next_anim = time.ticks_add(now, 9000 + (now % 5000))
        _draw()
        _flush()
