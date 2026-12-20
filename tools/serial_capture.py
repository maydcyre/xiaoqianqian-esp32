# -*- coding: utf-8 -*-
"""Robust serial capture: survives board USB re-enumeration, prints timestamped lines."""
import argparse
import sys
import time

import serial
import serial.tools.list_ports as lp


def find_port():
    cands = [p for p in lp.comports() if "303A" in (p.hwid or "").upper()]
    return (cands[0].device if cands else None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=30)
    ap.add_argument("--reboot", action="store_true")
    ap.add_argument("--port", default="")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    t_end = time.time() + a.seconds
    log = open(a.out, "a", encoding="utf-8") if a.out else None
    ser = None
    did_reset = False
    buf = b""
    while time.time() < t_end:
        if ser is None:
            port = a.port or find_port()
            if not port:
                time.sleep(0.3)
                continue
            try:
                ser = serial.Serial(port, 115200, timeout=0.2)
                time.sleep(0.3)
                if a.reboot and not did_reset:
                    ser.write(b"\x04")
                    did_reset = True
                ser.reset_input_buffer()
            except Exception:
                ser = None
                time.sleep(0.3)
                continue
        try:
            n = ser.in_waiting
            d = ser.read(n or 64)
            if d:
                buf += d
                while b"\n" in buf:
                    line, _, buf = buf.partition(b"\n")
                    s = line.decode("utf-8", "ignore").strip("\r\n ")
                    if s:
                        msg = "%6.1f %s" % (time.time() % 1000, s)
                        print(msg, flush=True)
                        if log:
                            log.write(msg + "\n")
                            log.flush()
        except Exception:
            try:
                ser.close()
            except Exception:
                pass
            ser = None
            buf = b""
            time.sleep(0.3)
    if ser:
        ser.close()
    if log:
        log.close()


if __name__ == "__main__":
    sys.exit(main())
