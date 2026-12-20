# -*- coding: utf-8 -*-
"""Convert a logo PNG into a 240x240 1-bit run-length image module for screen.py.

Usage:
    tools/.venv/Scripts/python.exe tools/gen_screen_image.py <input.png> <out.py>
        [--box 208] [--threshold 140] [--ink R,G,B]

Output module constants: W, H, BG=(255,255,255), INK=(r,g,b), ROWS (bytes).
ROWS layout: for each of H rows: [n_runs] + n_runs * [x, w] (all one byte);
screen.py fills each (x, y, w, 1) run in INK over BG with framebuf.fill_rect.
Only standard library (zlib/struct); supports 8-bit PNG color types 0/2/3/4/6.
"""
import argparse
import struct
import sys
import zlib

W = H = 240


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def decode_png_rgb(path):
    data = open(path, "rb").read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos = 8
    palette = None
    idat = bytearray()
    w = h = depth = ctype = interlace = 0
    while pos + 8 <= len(data):
        ln, typ = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if typ == b"IHDR":
            w, h, depth, ctype, _comp, _filt, interlace = struct.unpack(">IIBBBBB", body)
        elif typ == b"PLTE":
            palette = body
        elif typ == b"IDAT":
            idat += body
        elif typ == b"IEND":
            break
    if depth != 8 or interlace != 0:
        raise ValueError("only 8-bit non-interlaced PNG supported (depth=%d interlace=%d)" % (depth, interlace))
    chans = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ctype)
    if chans is None:
        raise ValueError("unsupported PNG color type %d" % ctype)
    raw = zlib.decompress(bytes(idat))
    stride = w * chans
    rows = []
    prev = bytearray(stride)
    off = 0
    for _y in range(h):
        ftype = raw[off]
        off += 1
        cur = bytearray(raw[off:off + stride])
        off += stride
        if ftype == 1:
            for i in range(chans, stride):
                cur[i] = (cur[i] + cur[i - chans]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                cur[i] = (cur[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = cur[i - chans] if i >= chans else 0
                cur[i] = (cur[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                left = cur[i - chans] if i >= chans else 0
                up = prev[i]
                ul = prev[i - chans] if i >= chans else 0
                cur[i] = (cur[i] + _paeth(left, up, ul)) & 0xFF
        elif ftype != 0:
            raise ValueError("bad PNG filter %d" % ftype)
        rows.append(cur)
        prev = cur

    def rgb_at(row, x):
        if ctype == 0:
            v = row[x]
            return v, v, v
        if ctype == 2:
            return row[x * 3], row[x * 3 + 1], row[x * 3 + 2]
        if ctype == 3:
            i = row[x] * 3
            return palette[i], palette[i + 1], palette[i + 2]
        if ctype == 4:
            v, a = row[x * 2], row[x * 2 + 1]
            if a < 128:
                return 255, 255, 255
            return (v, v, v) if a == 255 else tuple((c * a + 255 * (255 - a)) // 255 for c in (v, v, v))
        r, g, b, a = row[x * 4], row[x * 4 + 1], row[x * 4 + 2], row[x * 4 + 3]
        if a >= 255:
            return r, g, b
        k = a
        return ((r * k + 255 * (255 - k)) // 255,
                (g * k + 255 * (255 - k)) // 255,
                (b * k + 255 * (255 - k)) // 255)

    out = []
    for row in rows:
        rgb = bytearray(w * 3)
        for x in range(w):
            r, g, b = rgb_at(row, x)
            rgb[x * 3] = r
            rgb[x * 3 + 1] = g
            rgb[x * 3 + 2] = b
        out.append(rgb)
    return w, h, out


def lum(r, g, b):
    return (r * 299 + g * 587 + b * 114) // 1000


def build_rle(w, h, rgb_rows, box=208, threshold=140, ink_arg=None):
    # locate ink bbox
    x0, y0, x1, y1 = w, h, -1, -1
    for y in range(h):
        row = rgb_rows[y]
        for x in range(w):
            if lum(row[x * 3], row[x * 3 + 1], row[x * 3 + 2]) < threshold:
                if x < x0:
                    x0 = x
                if x > x1:
                    x1 = x
                if y < y0:
                    y0 = y
                if y > y1:
                    y1 = y
    if x1 < 0:
        raise ValueError("no dark pixels found under threshold %d" % threshold)
    bw, bh = x1 - x0 + 1, y1 - y0 + 1
    scale = min(box / float(bw), box / float(bh))
    dw = max(1, int(round(bw * scale)))
    dh = max(1, int(round(bh * scale)))
    ox = (W - dw) // 2
    oy = (H - dh) // 2

    # ink color: mean of the darkest pixels in bbox
    sr = sg = sb = cnt = 0
    for y in range(y0, y1 + 1):
        row = rgb_rows[y]
        for x in range(x0, x1 + 1):
            r, g, b = row[x * 3], row[x * 3 + 1], row[x * 3 + 2]
            if lum(r, g, b) < 110:
                sr += r
                sg += g
                sb += b
                cnt += 1
    if ink_arg:
        ink = tuple(int(v) for v in ink_arg.split(","))
    elif cnt:
        ink = (sr // cnt, sg // cnt, sb // cnt)
    else:
        ink = (35, 24, 21)

    # area-average downscale to 1-bit
    bits = [[0] * W for _ in range(H)]
    for dy in range(dh):
        sy0 = y0 + dy * bh / float(dh)
        sy1 = y0 + (dy + 1) * bh / float(dh)
        for dx in range(dw):
            sx0 = x0 + dx * bw / float(dw)
            sx1 = x0 + (dx + 1) * bw / float(dw)
            total = 0.0
            area = 0.0
            for sy in range(int(sy0), min(int(sy1) + 1, y1 + 1)):
                oy0 = max(sy, sy0)
                oy1 = min(sy + 1, sy1)
                if oy1 <= oy0:
                    continue
                row = rgb_rows[sy]
                for sx in range(int(sx0), min(int(sx1) + 1, x1 + 1)):
                    ox0 = max(sx, sx0)
                    ox1 = min(sx + 1, sx1)
                    if ox1 <= ox0:
                        continue
                    a = (oy1 - oy0) * (ox1 - ox0)
                    l = lum(row[sx * 3], row[sx * 3 + 1], row[sx * 3 + 2])
                    total += a * l
                    area += a
            if area and total / area < threshold:
                bits[oy + dy][ox + dx] = 1

    data = bytearray()
    runs_total = 0
    for y in range(H):
        row = bits[y]
        runs = []
        x = 0
        while x < W:
            if row[x]:
                s = x
                while x < W and row[x]:
                    x += 1
                runs.append((s, x - s))
            else:
                x += 1
        if len(runs) > 255:
            raise ValueError("too many runs on row %d" % y)
        data.append(len(runs))
        for s, ln in runs:
            data.append(s)
            data.append(ln)
        runs_total += len(runs)
    return bytes(data), ink, (x0, y0, x1, y1), (dw, dh, ox, oy, scale), runs_total, [row[:] for row in bits]


def emit_module(path, rows_bytes, ink, source):
    lines = [
        "# -*- coding: utf-8 -*-",
        "# Auto-generated by tools/gen_screen_image.py from %s -- do not edit by hand." % source,
        "# 240x240 1-bit RLE: per row [n_runs] + n_runs * [x, width]; screen.py draws fill_rect(x,y,w,1).",
        "W = %d" % W,
        "H = %d" % H,
        "BG = (255, 255, 255)",
        "INK = (%d, %d, %d)" % ink,
        "ROWS = (",
    ]
    for i in range(0, len(rows_bytes), 24):
        chunk = rows_bytes[i:i + 24]
        lines.append('    b"' + "".join("\\x%02x" % b for b in chunk) + '"')
    lines.append(")")
    open(path, "w", encoding="utf-8", newline="\n").write("\n".join(lines) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("output")
    ap.add_argument("--box", type=int, default=208)
    ap.add_argument("--threshold", type=int, default=140)
    ap.add_argument("--ink", default="")
    a = ap.parse_args()
    w, h, rows = decode_png_rgb(a.input)
    data, ink, bbox, geom, runs, _bits = build_rle(
        w, h, rows, box=a.box, threshold=a.threshold, ink_arg=a.ink or None)
    emit_module(a.output, data, ink, "%s (%dx%d)" % (a.input.replace("\\", "/").split("/")[-1], w, h))
    print("src %dx%d bbox %s -> dest %dx%d @(%d,%d) scale %.3f" % (w, h, bbox, geom[0], geom[1], geom[2], geom[3], geom[4]))
    print("ink=%s runs=%d bytes=%d -> %s" % (ink, runs, len(data), a.output))


if __name__ == "__main__":
    main()
