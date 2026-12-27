# -*- coding: utf-8 -*-
"""LAN IP helper that also works on a hotspot phone without a default route."""
import os
import re
import shutil
import socket
import subprocess


def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    finally:
        s.close()
    for cmd in (["ip", "-4", "addr"], ["ifconfig"]):
        if not shutil.which(cmd[0]):
            continue
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout
        except Exception:
            continue
        ips = [m.group(1) for m in re.finditer(r"inet (?:addr:)?(\d+\.\d+\.\d+\.\d+)", out)
               if not m.group(1).startswith("127.")]
        for ip in ips:
            if ip.startswith("192.168."):
                return ip
        for ip in ips:
            if ip.startswith(("10.", "172.")):
                return ip
    return "127.0.0.1"


def _bcast(ip, mask):
    try:
        ip_i = int.from_bytes(socket.inet_aton(ip), "big")
        m_i = int.from_bytes(socket.inet_aton(mask), "big")
        if m_i == 0:
            return None
        b = (ip_i & m_i) | (0xFFFFFFFF ^ m_i)
        return socket.inet_ntoa(b.to_bytes(4, "big"))
    except Exception:
        return None


def broadcast_targets():
    """Return [(local_ip, subnet_broadcast)] for every non-loopback IPv4 interface.

    Windows 255.255.255.255 only leaves through the default-route adapter, so a
    board on the phone-hotspot WLAN never sees it while Ethernet is also up.
    Sending to each adapter's own subnet broadcast lets the board discover the
    hotspot-side IP (and survive IP changes) without reflashing.
    """
    out = []

    def add(ip, mask="255.255.255.0"):
        if not ip or ip.startswith("127.") or ip.startswith("169.254."):
            return
        b = _bcast(ip, mask or "255.255.255.0")
        if b and all(ip != x[0] for x in out):
            out.append((ip, b))

    try:
        if os.name == "nt":
            raw = subprocess.run(["ipconfig"], capture_output=True, timeout=3).stdout
            lines = raw.decode("gb18030", "ignore").splitlines()
            cur_ip, age = "", 0
            for line in lines:
                if "IPv4" in line:
                    m = re.search(r"(\d+\.\d+\.\d+\.\d+)", line)
                    if m:
                        cur_ip, age = m.group(1), 0
                        # the mask may sit on the same line in rare outputs
                        mm = re.search(r"255\.\d+\.\d+\.\d+", line)
                        if mm and "掩码" in line:
                            add(cur_ip, mm.group(0))
                            cur_ip = ""
                    continue
                if cur_ip:
                    age += 1
                    m = re.search(r"(\d+\.\d+\.\d+\.\d+)", line)
                    if m and ("掩码" in line or "Mask" in line or "mask" in line):
                        add(cur_ip, m.group(1))
                        cur_ip = ""
                    elif age > 4:
                        add(cur_ip)
                        cur_ip = ""
        elif shutil.which("ip"):
            txt = subprocess.run(["ip", "-4", "-o", "addr"], capture_output=True,
                                 text=True, timeout=3).stdout
            for m in re.finditer(r"inet (\d+\.\d+\.\d+\.\d+)/(\d+)", txt):
                ip, pfx = m.group(1), int(m.group(2))
                mask = ((0xFFFFFFFF << (32 - pfx)) & 0xFFFFFFFF).to_bytes(4, "big")
                add(ip, socket.inet_ntoa(mask))
    except Exception:
        pass
    if not out:
        ip = local_ip()
        if ip and ip != "127.0.0.1":
            add(ip)
    return out
