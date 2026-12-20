# Ad-hoc INMP441 diagnostics over REPL: python diag.py (run via import diag)
import time
from array import array

from machine import I2S, Pin


def stats(rx, blocks, frames=400, label=""):
    buf = bytearray(frames * 8)
    for b in range(blocks):
        n = rx.readinto(buf)
        n -= n % 8
        if not n:
            print(label, "empty")
            continue
        a = array("i", buf[:n])
        l = [a[i] >> 8 for i in range(0, len(a), 2)]
        r = [a[i] >> 8 for i in range(1, len(a), 2)]
        print(label, "blk", b, "n", n,
              "L min/max/avg", min(l), max(l), sum(l) // len(l),
              "R min/max/avg", min(r), max(r), sum(r) // len(r))
        if b == blocks - 1:
            print(label, "Lsamp", l[:12])
            print(label, "Rsamp", r[:12])


print("=== diag start ===")
for bits in (32, 16):
    for mode_name, mode in (("STEREO", I2S.STEREO), ("MONO", I2S.MONO)):
        try:
            rx = I2S(0, sck=Pin(5), ws=Pin(4), sd=Pin(6), mode=I2S.RX,
                     bits=bits, format=mode, rate=16000, ibuf=16384)
        except Exception as e:
            print("cfg fail", bits, mode_name, repr(e))
            continue
        time.sleep_ms(100)
        stats(rx, 4, 400, "I2S bits=%d %s" % (bits, mode_name))
        rx.deinit()
        time.sleep_ms(100)
print("=== diag end ===")
