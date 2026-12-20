# -*- coding: utf-8 -*-
"""Read serial output from the MicroPython board (auto-finds 303A port).

Usage:
    python tools/serial_watch.py            # read for --seconds
    python tools/serial_watch.py --reboot   # send Ctrl-D first, then read
    python tools/serial_watch.py --port COM10 --seconds 20
"""
import argparse
import sys
import time

import serial
from serial.tools import list_ports


def find_port():
    cands = [p for p in list_ports.comports() if "303A" in (p.hwid or "").upper()]
    native = [p for p in cands if "303A:4001" in (p.hwid or "").upper()]
    return (native or cands or [None])[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="")
    ap.add_argument("--seconds", type=float, default=10.0)
    ap.add_argument("--idle", type=float, default=1.5)
    ap.add_argument("--reboot", action="store_true")
    a = ap.parse_args()
    port = a.port
    if not port:
        p = find_port()
        port = p.device if p else None
    if not port:
        print("no ESP port", file=sys.stderr)
        return 2
    ser = None
    for _ in range(10):
        try:
            ser = serial.Serial(port, 115200, timeout=0.2)
            break
        except Exception as e:
            last = e
            time.sleep(0.5)
    if ser is None:
        print("open failed: %r" % (last,), file=sys.stderr)
        return 2
    try:
        time.sleep(0.3)
        ser.reset_input_buffer()
        if a.reboot:
            ser.write(b"\x04")
        end = time.time() + a.seconds
        out = b""
        while time.time() < end:
            n = ser.in_waiting
            if n:
                out += ser.read(n)
                end = min(end, time.time() + a.idle) if not a.reboot else max(end, time.time() + a.idle)
                if a.reboot:
                    end = time.time() + a.idle
            else:
                time.sleep(0.05)
        text = out.decode("utf-8", "ignore")
        sys.stdout.write(text)
        if not text.endswith("\n"):
            sys.stdout.write("\n")
        return 0
    finally:
        ser.close()


if __name__ == "__main__":
    raise SystemExit(main())
