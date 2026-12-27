# Host-side checks for firmware_mp/netcfg.py provisioning hardening (WPA2 + PIN).
import io
import os
import re
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FW = os.path.join(ROOT, "firmware_mp")


class FakeWLAN:
    PM_NONE = 0
    instances = {}

    def __init__(self, iface):
        self.iface = iface
        self._active = False
        self._ifconfig = ("0.0.0.0", "0.0.0.0", "0.0.0.0", "0.0.0.0")
        self.configs = []
        self.connected = False

    def active(self, *args):
        if args:
            self._active = bool(args[0])
            if not self._active:
                self._ifconfig = ("0.0.0.0", "0.0.0.0", "0.0.0.0", "0.0.0.0")
        return self._active

    def config(self, **kwargs):
        self.configs.append(kwargs)

    def ifconfig(self, *args):
        if args:
            self._ifconfig = tuple(args[0])
        return self._ifconfig

    def scan(self):
        return [
            (b"HomeNet", b"aa", 1, -40, 3, 0),
            (b"OtherNet", b"bb", 6, -70, 3, 0),
            (b"XiaoQianQian-Setup", b"cc", 11, -20, 3, 0),
        ]

    def connect(self, ssid, pwd=None):
        self.connected = True
        return 1

    def isconnected(self):
        return self.connected

    def disconnect(self):
        self.connected = False


def WLAN(iface):
    if iface not in FakeWLAN.instances:
        FakeWLAN.instances[iface] = FakeWLAN(iface)
    return FakeWLAN.instances[iface]


net = types.ModuleType("network")
net.STA_IF = 0
net.AP_IF = 1
net.AUTH_OPEN = 0
net.AUTH_WEP = 1
net.AUTH_WPA_PSK = 2
net.AUTH_WPA2_PSK = 3
net.AUTH_WPA_WPA2_PSK = 4
net.WLAN = WLAN
sys.modules["network"] = net

cfg = types.ModuleType("config")
cfg.AP_SSID = "XiaoQianQian-Setup"
cfg.AP_IP = "192.168.4.1"
cfg.WIFI_TXPOWER = 8
cfg.SSID = ""
cfg.PASS = ""
cfg.HOST = "127.0.0.1"
cfg.PORT = 8000
sys.modules["config"] = cfg

scr = types.ModuleType("screen")
screen_calls = []


def fake_show_setup(*args):
    screen_calls.append(args)


scr.show_setup = fake_show_setup
sys.modules["screen"] = scr

sys.path.insert(0, FW)
import netcfg  # noqa: E402

td = tempfile.TemporaryDirectory()
netcfg.WIFI_FILE = os.path.join(td.name, "wifi.json")
netcfg._sleep_ms = lambda ms: None
ap = FakeWLAN.instances[net.AP_IF] = WLAN(net.AP_IF)
sta = FakeWLAN.instances[net.STA_IF] = WLAN(net.STA_IF)

netcfg.upsert_profile("HomeNet", "secretpass")
assert netcfg.profile_for("HomeNet")["pass"] == "secretpass"

# --- secrets + WPA2 AP config ---
netcfg._new_setup_session()
ap_pass = netcfg._ap_password
pin = netcfg._setup_pin
assert len(ap_pass) == 12 and all(c in netcfg._RAND_CHARS for c in ap_pass), ap_pass
assert len(pin) == 6 and pin.isdigit(), pin
assert ap_pass != pin

out = io.StringIO()
old_stdout = sys.stdout
sys.stdout = out
try:
    ok = netcfg._start_ap()
finally:
    sys.stdout = old_stdout
log = out.getvalue()
assert ok is True
essid_cfgs = [c for c in ap.configs if "essid" in c]
assert essid_cfgs, ap.configs
last = essid_cfgs[-1]
assert last["essid"] == cfg.AP_SSID
assert last["authmode"] == net.AUTH_WPA2_PSK
assert last["password"] == ap_pass
assert "authmode" in last and last["authmode"] != net.AUTH_OPEN
assert screen_calls and screen_calls[-1] == (cfg.AP_SSID, ap_pass, pin, cfg.AP_IP)
assert ap_pass not in log and pin not in log, log
assert "WPA2" in log

# fail-closed: no open AP fallback if WPA2 config fails
old_config = ap.config
ap.config = lambda **kw: (_ for _ in ()).throw(Exception("wpa2 unsupported"))
netcfg._new_setup_session()
netcfg._ap_key = None
out = io.StringIO()
old_stdout = sys.stdout
sys.stdout = out
try:
    ok = netcfg._start_ap()
finally:
    sys.stdout = old_stdout
ap.config = old_config
assert ok is False and ap.active() is False
assert ap_pass not in out.getvalue()


class FakeConn:
    def __init__(self, req):
        self.req = req
        self.sent = bytearray()

    def settimeout(self, t):
        pass

    def recv(self, n):
        if not self.req:
            return b""
        chunk, self.req = self.req[:n], self.req[n:]
        return chunk

    def send(self, data):
        self.sent.extend(data)
        return len(data)


def request(method, path, body=b"", cookie=""):
    if isinstance(body, str):
        body = body.encode("utf-8")
    head = "%s %s HTTP/1.1\r\nHost: 192.168.4.1\r\n" % (method, path)
    if cookie:
        head += "Cookie: %s\r\n" % cookie
    if body:
        head += ("Content-Type: application/x-www-form-urlencoded\r\n"
                 "Content-Length: %d\r\n" % len(body))
    req = (head + "\r\n").encode("utf-8") + body
    conn = FakeConn(req)
    out_buf = io.StringIO()
    old = sys.stdout
    sys.stdout = out_buf
    try:
        pending, msg = netcfg._handle_http(conn, "prev")
    finally:
        sys.stdout = old
    raw = bytes(conn.sent)
    hdrs, _, rbody = raw.partition(b"\r\n\r\n")
    return hdrs.decode("utf-8", "replace"), rbody, pending, msg, out_buf.getvalue()


# --- unauthenticated gate ---
netcfg._new_setup_session()
ap_pass = netcfg._ap_password
pin = netcfg._setup_pin
assert scr is not None
netcfg._start_ap()

h, b, pending, msg, log = request("GET", "/")
body = b.decode("utf-8")
assert h.startswith("HTTP/1.1 200")
assert "配网验证" in body and "HomeNet" not in body and "secretpass" not in body
assert pin not in body and ap_pass not in body
assert pending is None

h, b, pending, msg, log = request("GET", "/scan")
assert h.startswith("HTTP/1.1 401")
assert "HomeNet" not in b.decode("utf-8")

h, b, pending, msg, log = request("POST", "/save", "ssid=EvilNet&pass=evilpass")
assert h.startswith("HTTP/1.1 401")
assert netcfg.profile_for("EvilNet") is None
assert "evilpass" not in b.decode("utf-8")

h, b, pending, msg, log = request("POST", "/forget", "ssid=HomeNet")
assert h.startswith("HTTP/1.1 401")
assert netcfg.profile_for("HomeNet") is not None

# --- PIN attempts + lockout ---
wrong = "000000" if pin != "000000" else "111111"
for i in range(4):
    h, b, pending, msg, log = request("POST", "/login", "pin=" + wrong)
    assert h.startswith("HTTP/1.1 401"), h
    assert pin not in b.decode("utf-8")
h, b, pending, msg, log = request("POST", "/login", "pin=" + wrong)
assert h.startswith("HTTP/1.1 429"), h
h, b, pending, msg, log = request("POST", "/login", "pin=" + pin)
assert h.startswith("HTTP/1.1 429"), h
assert "Retry-After" in h
netcfg._pin_lock_until = netcfg.ticks_ms() - 1
h, b, pending, msg, log = request("POST", "/login", "pin=" + pin)
assert h.startswith("HTTP/1.1 303"), h
m = re.search(r"Set-Cookie: qsetup=([0-9a-f]+); Path=/; HttpOnly; SameSite=Strict", h)
assert m, h
token = m.group(1)
assert len(token) == 32 and token != pin and token != ap_pass
cookie = "qsetup=" + token
assert "Set-Cookie" not in b.decode("utf-8", "ignore")

# --- authenticated management ---
h, b, pending, msg, log = request("GET", "/", cookie=cookie)
body = b.decode("utf-8")
assert h.startswith("HTTP/1.1 200")
assert "HomeNet" in body and "secretpass" not in body
assert pin not in body and ap_pass not in body

h, b, pending, msg, log = request("GET", "/", cookie="qsetup=" + "0" * 32)
assert h.startswith("HTTP/1.1 200")
assert "配网验证" in b.decode("utf-8") and "HomeNet" not in b.decode("utf-8")

h, b, pending, msg, log = request("GET", "/scan", cookie=cookie)
assert h.startswith("HTTP/1.1 200")
assert "HomeNet" in b.decode("utf-8") and "XiaoQianQian-Setup" not in b.decode("utf-8")

h, b, pending, msg, log = request("POST", "/save", "ssid=NewNet&pass=newsecret", cookie=cookie)
assert h.startswith("HTTP/1.1 200"), h
assert pending == "NewNet"
assert "NewNet" in b.decode("utf-8") and "newsecret" not in b.decode("utf-8")
assert netcfg.profile_for("NewNet")["pass"] == "newsecret"

h, b, pending, msg, log = request("GET", "/", cookie=cookie)
assert "NewNet" in b.decode("utf-8") and "newsecret" not in b.decode("utf-8")

h, b, pending, msg, log = request("POST", "/forget", "ssid=HomeNet", cookie=cookie)
assert h.startswith("HTTP/1.1 303")
assert netcfg.profile_for("HomeNet") is None and netcfg.profile_for("NewNet") is not None

# --- new provisioning session rotates secrets and drops old cookies ---
old_pin = netcfg._setup_pin
old_ap_pass = netcfg._ap_password
netcfg._new_setup_session()
assert netcfg._setup_pin != old_pin
assert netcfg._ap_password != old_ap_pass
assert not netcfg._authed(cookie)

# --- provision() starts WPA2 AP, rotates session, stops AP on success ---
netcfg._new_setup_session()
before_pin = netcfg._setup_pin
before_ap_pass = netcfg._ap_password
saved_serve = netcfg._serve_prov
saved_open = netcfg._open_prov_sockets
saved_connect = netcfg.connect
closed = {"sockets": 0, "connect": 0}


def fake_open():
    return object(), object()


def fake_close(s):
    closed["sockets"] += 1


def fake_serve(hs, ds, msg):
    return "NewNet", "已保存：NewNet，正在连接..."


def fake_connect(timeout_ms=0, only_ssid=None):
    closed["connect"] += 1
    return only_ssid == "NewNet"


netcfg._open_prov_sockets = fake_open
netcfg._close_sock = fake_close
netcfg._serve_prov = fake_serve
netcfg.connect = fake_connect
try:
    out = io.StringIO()
    old_stdout = sys.stdout
    sys.stdout = out
    try:
        done = netcfg.provision()
    finally:
        sys.stdout = old_stdout
finally:
    netcfg._serve_prov = saved_serve
    netcfg._open_prov_sockets = saved_open
    netcfg.connect = saved_connect
assert done is True and closed["connect"] == 1 and closed["sockets"] == 2
assert ap.active() is False
assert netcfg._setup_pin != before_pin and netcfg._ap_password != before_ap_pass
assert netcfg._setup_pin not in out.getvalue() and netcfg._ap_password not in out.getvalue()

print("ALL NETCFG HARDENING CHECKS PASSED")
td.cleanup()
