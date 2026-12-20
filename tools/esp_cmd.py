# -*- coding: utf-8 -*-
"""Send one command line to the board over USB serial and print its replies.

Usage:
    python tools/esp_cmd.py PING
    python tools/esp_cmd.py TONE 880 300
    python tools/esp_cmd.py --port COM9 MIC 1000
    python tools/esp_cmd.py --timeout 3 SWEEP
"""
import argparse
import sys
import time

import serial
from serial.tools import list_ports


def find_esp_port():
    cands = [p for p in list_ports.comports()
             if "303A" in (p.hwid or "").upper() or "1A86" in (p.hwid or "").upper()]
    if not cands:
        return None
    native = [p for p in cands if "303A:1001" in (p.hwid or "").upper()]
    return (native or cands)[0].device


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="")
    ap.add_argument("--timeout", type=float, default=2.0)
    ap.add_argument("cmd", nargs="+")
    a = ap.parse_args()

    port = a.port or find_esp_port()
    if not port:
        print("no ESP port found; pass --port COMx", file=sys.stderr)
        return 2
    cmd = " ".join(a.cmd).upper()

    s = serial.Serial(port, 115200, timeout=0.1)
    try:
        time.sleep(0.2)
        s.reset_input_buffer()
        s.write((cmd + "\n").encode())
        end = time.time() + a.timeout
        out = []
        while time.time() < end:
            line = s.readline()
            if line:
                text = line.decode("utf-8", "replace").strip()
                if text:
                    out.append(text)
                    end = time.time() + 0.4
        print("\n".join(out) if out else "<no reply>")
        return 0
    finally:
        s.close()


if __name__ == "__main__":
    raise SystemExit(main())
