# -*- coding: utf-8 -*-
"""Pause the board's main.py, watch unused/button-candidate GPIOs for level changes,
print one line per change (flush), then soft-reboot the board back into main.py."""
import argparse
import time

import serial

PINS = [0, 1, 2, 3, 8, 9, 10, 11, 12, 13, 17, 18, 38, 39, 43, 44, 46]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM10")
    ap.add_argument("--seconds", type=int, default=150)
    a = ap.parse_args()
    s = serial.Serial(a.port, 115200, timeout=0.3)
    time.sleep(0.2)
    s.write(b"\x03"); time.sleep(0.4)
    s.write(b"\x03"); time.sleep(0.4)
    s.read(16384)
    s.write(b"\x01"); time.sleep(0.3)
    s.read(4096)
    code = (
        b"import time\n"
        b"from machine import Pin\n"
        b"pins = " + repr(PINS).encode() + b"\n"
        b"ps = [Pin(n, Pin.IN, Pin.PULL_UP) for n in pins]\n"
        b"last = [p.value() for p in ps]\n"
        b"print('WATCH_START', list(zip(pins, last)))\n"
        b"t0 = time.ticks_ms()\n"
        b"hb = 0\n"
        b"while time.ticks_diff(time.ticks_ms(), t0) < " + str(a.seconds * 1000).encode() + b":\n"
        b"    for i in range(len(ps)):\n"
        b"        v = ps[i].value()\n"
        b"        if v != last[i]:\n"
        b"            last[i] = v\n"
        b"            print('CHG pin', pins[i], '->', v, 't', time.ticks_diff(time.ticks_ms(), t0))\n"
        b"    if time.ticks_diff(time.ticks_ms(), t0) > (hb + 1) * 30000:\n"
        b"        hb += 1\n"
        b"        print('HB', hb * 30, 'pin0', ps[0].value())\n"
        b"    time.sleep_ms(4)\n"
        b"print('WATCH_DONE')\n"
    )
    s.write(code)
    s.write(b"\x04")
    t_end = time.time() + a.seconds + 15
    buf = b""
    done = False
    while time.time() < t_end:
        d = s.read(4096)
        if d:
            buf += d
            while b"\r\n" in buf:
                line, _, buf = buf.partition(b"\r\n")
                txt = line.decode("utf-8", "replace").strip()
                if txt and "WATCH_START" in txt:
                    print("WATCH", txt, flush=True)
                elif txt.startswith("CHG") or txt.startswith("HB"):
                    print(txt, flush=True)
                elif "Error" in txt or "Traceback" in txt:
                    print("ERR", txt, flush=True)
                    done = True
                if "WATCH_DONE" in txt:
                    print("WATCH_DONE", flush=True)
                    done = True
            if done or b"Traceback" in buf:
                break
    time.sleep(0.5)
    try:
        s.write(b"\x02"); time.sleep(0.3)
        s.read(4096)
        s.write(b"\x04")
        time.sleep(1.0)
    finally:
        s.close()
    print("REBOOTED", flush=True)


if __name__ == "__main__":
    main()
