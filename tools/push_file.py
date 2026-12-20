"""Push a local file to the MicroPython board over the raw REPL, chunked + verified.

Usage: python push_file.py <local_path> <remote_name>
No flow control on this link, so base64 lines stay short and paced; the board
echoes every byte it receives and a long line can silently truncate.
"""
import base64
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
CHUNK = 400
PACE = 0.06


def drain(ser, seconds=0.05):
    end = time.time() + seconds
    while time.time() < end:
        n = ser.in_waiting
        if n:
            ser.read(n)
            end = time.time() + 0.02
        else:
            time.sleep(0.005)


def read_for(ser, seconds):
    out = b""
    end = time.time() + seconds
    while time.time() < end:
        n = ser.in_waiting
        if n:
            out += ser.read(n)
            end = time.time() + 0.2
        else:
            time.sleep(0.01)
    return out.decode("utf-8", "ignore")


def main(local, remote):
    data = open(local, "rb").read()
    b64 = base64.b64encode(data).decode("ascii")

    ser = serial.Serial(PORT, BAUD, timeout=0.2)
    time.sleep(2.5)
    drain(ser, 0.1)
    for _ in range(3):
        ser.write(b"\x03")
        time.sleep(0.2)
    drain(ser, 0.2)

    # Back up an existing remote file, then clear the temp variable.
    ser.write(("import os, ubinascii\r\n").encode())
    drain(ser, 0.1)
    ser.write(("print(os.listdir())\r\n").encode())
    drain(ser, 0.3)
    ser.write(("parts=[]\r\n").encode())
    drain(ser, 0.05)

    for i in range(0, len(b64), CHUNK):
        line = "parts.append(ubinascii.a2b_base64('%s'))\r\n" % b64[i:i + CHUNK]
        ser.write(line.encode("ascii"))
        drain(ser, PACE)

    ser.write(("f=open('%s','wb')\r\nf.write(b''.join(parts))\r\nf.close()\r\n"
               % remote).encode("ascii"))
    drain(ser, 0.2)
    ser.write(("print('SIZE', len(open('%s','rb').read()))\r\n" % remote).encode("ascii"))
    msg = read_for(ser, 1.5)
    ser.close()

    hit = [x for x in msg.splitlines() if x.startswith("SIZE")]
    if hit and str(len(data)) in hit[0]:
        print("OK", remote, len(data), "bytes")
        return 0
    print("FAIL", remote, "local", len(data), "board", hit)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], sys.argv[2]))
