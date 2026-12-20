"""Run a snippet of MicroPython on the board via the raw REPL and print stdout/stderr.

Usage: SER_PORT=COM10 python tools/esp_repl.py path/to/snippet.py
       SER_PORT=COM10 python tools/esp_repl.py -c "print(1+1)"
"""
import os
import sys
import time

import serial

def _find_port():
    env = os.environ.get("SER_PORT", "").strip()
    if env:
        return env
    try:
        from serial.tools import list_ports
        cands = [p.device for p in list_ports.comports()
                 if "303A" in (p.hwid or "").upper()]
        if cands:
            return cands[0]
    except Exception:
        pass
    return "COM8" if os.name == "nt" else "/dev/ttyACM0"


PORT = _find_port()
BAUD = 115200


def read_until(ser, marker, timeout):
    buf = b""
    end = time.time() + timeout
    while time.time() < end:
        n = ser.in_waiting
        if n:
            chunk = ser.read(n)
            buf += chunk
            if b"raw REPL" not in chunk:
                sys.stdout.write(chunk.decode("utf-8", "replace"))
                sys.stdout.flush()
            if marker in buf:
                return buf
        else:
            time.sleep(0.01)
    return buf


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "-c":
        code = sys.argv[2]
    else:
        code = open(sys.argv[1], "r", encoding="utf-8").read()

    ser = serial.Serial(PORT, BAUD, timeout=0.2)
    try:
        time.sleep(0.3)
        ser.reset_input_buffer()
        ser.write(b"\x03\x03")
        time.sleep(0.3)
        ser.reset_input_buffer()
        ser.write(b"\x01")
        r = read_until(ser, b"raw REPL; CTRL-B to exit\r\n>", 3)
        if b"raw REPL" not in r:
            print("NO RAW REPL:", r[-200:])
            return 1
        ser.write(code.encode("utf-8"))
        time.sleep(0.05)
        ser.write(b"\x04")
        out = read_until(ser, b"\x04\x04>", 90)
        if b"\x04\x04>" not in out:
            print("\n(timed out / disconnected)")
            return 1
        return 0
    finally:
        try:
            ser.write(b"\x02")
        except Exception:
            pass
        try:
            ser.close()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
