# MicroPython board side: multi-WiFi memory + SoftAP setup portal.
# Stored networks live in /wifi.json as [{"ssid": "...", "pass": "..."}]; passwords
# are never printed or echoed back to the setup page.

import json
import os
import socket
import time

import network
import config

try:
    ticks_ms = time.ticks_ms
    ticks_diff = time.ticks_diff
except AttributeError:  # CPython host test
    def ticks_ms():
        return int(time.time() * 1000)

    def ticks_diff(a, b):
        return a - b

WIFI_FILE = "/wifi.json"
WIFI_MAX = 6
AP_SSID = getattr(config, "AP_SSID", "XiaoQianQian-Setup")
AP_IP = getattr(config, "AP_IP", "192.168.4.1")
TX_POWER = getattr(config, "WIFI_TXPOWER", 8)
RETRY_MS = 20000          # while in setup mode, quietly retry saved WiFi this often
CONNECT_TIMEOUT_MS = 12000
AP_PASS_LEN = 12
PIN_LEN = 6
PIN_MAX_FAILS = 5
PIN_LOCK_MS = 30000
SESSION_MAX = 4
_RAND_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_HEX_CHARS = "0123456789abcdef"

wlan = network.WLAN(network.STA_IF)
ap = network.WLAN(network.AP_IF)
_feed = lambda: None

_ap_password = ""
_setup_pin = ""
_ap_key = None
_sessions = []
_pin_fails = 0
_pin_lock_until = 0


def set_feed(fn):
    global _feed
    _feed = fn if fn is not None else (lambda: None)


def _sleep_ms(ms):
    if hasattr(time, "sleep_ms"):
        time.sleep_ms(ms)
    else:
        time.sleep(ms / 1000.0)


def _apply_radio():
    try:
        wlan.config(txpower=TX_POWER)
    except Exception as e:
        print("txpower err", repr(e))
    try:
        wlan.config(pm=getattr(network.WLAN, "PM_NONE", 0))
    except Exception as e:
        print("pm err", repr(e))


# ------------------------------------------------------------------ persisted profiles
def _norm_profiles(obj):
    out = []
    if not isinstance(obj, list):
        return out
    seen = set()
    for it in obj:
        if not isinstance(it, dict):
            continue
        ssid = it.get("ssid")
        pwd = it.get("pass", "")
        if not isinstance(ssid, str) or not ssid:
            continue
        if pwd is None:
            pwd = ""
        if not isinstance(pwd, str):
            pwd = str(pwd)
        if ssid in seen or "\x00" in ssid or "\x00" in pwd:
            continue
        try:
            if len(ssid.encode("utf-8")) > 32 or len(pwd.encode("utf-8")) > 64:
                continue
        except Exception:
            continue
        seen.add(ssid)
        out.append({"ssid": ssid, "pass": pwd})
        if len(out) >= WIFI_MAX:
            break
    return out


def _read_profiles_file():
    try:
        f = open(WIFI_FILE, "r")
        try:
            raw = f.read()
        finally:
            f.close()
    except OSError:
        return None
    try:
        obj = json.loads(raw)
    except Exception:
        return None
    if not isinstance(obj, list):
        return None
    return _norm_profiles(obj)


def wifi_profiles():
    stored = _read_profiles_file()
    if stored is not None:
        return stored
    ssid = getattr(config, "SSID", "")
    pwd = getattr(config, "PASS", "")
    if ssid:
        return [{"ssid": ssid, "pass": pwd}]
    return []


def save_wifi_profiles(profiles):
    profiles = _norm_profiles(profiles)
    data = json.dumps(profiles)
    tmp = WIFI_FILE + ".tmp"
    f = open(tmp, "w")
    try:
        f.write(data)
    finally:
        f.close()
    try:
        os.remove(WIFI_FILE)
    except OSError:
        pass
    os.rename(tmp, WIFI_FILE)
    return profiles


def seed_wifi_file():
    if _read_profiles_file() is None:
        save_wifi_profiles(wifi_profiles())


def profile_for(ssid):
    for p in wifi_profiles():
        if p["ssid"] == ssid:
            return p
    return None


def upsert_profile(ssid, pwd):
    profiles = [p for p in wifi_profiles() if p["ssid"] != ssid]
    profiles.insert(0, {"ssid": ssid, "pass": pwd})
    save_wifi_profiles(profiles[:WIFI_MAX])


def forget_profile(ssid):
    profiles = [p for p in wifi_profiles() if p["ssid"] != ssid]
    save_wifi_profiles(profiles)


# ------------------------------------------------------------------ WiFi scan / connect
def scan_list():
    try:
        wlan.active(True)
    except Exception:
        pass
    res = None
    for _ in range(2):
        try:
            res = wlan.scan()
            break
        except Exception as e:
            print("wifi scan err", repr(e))
            _sleep_ms(300)
    if not res:
        return []
    best = {}
    for it in res:
        try:
            raw = it[0]
            if isinstance(raw, (bytes, bytearray)):
                ssid = raw.decode("utf-8")
            else:
                ssid = str(raw)
            rssi = int(it[3])
        except Exception:
            continue
        if not ssid or ssid == AP_SSID:
            continue
        if ssid not in best or rssi > best[ssid]:
            best[ssid] = rssi
    out = [{"ssid": k, "rssi": v} for k, v in best.items()]
    i = 1
    while i < len(out):
        cur = out[i]
        j = i - 1
        while j >= 0 and out[j]["rssi"] < cur["rssi"]:
            out[j + 1] = out[j]
            j -= 1
        out[j + 1] = cur
        i += 1
    return out[:20]


def connect(timeout_ms=CONNECT_TIMEOUT_MS, only_ssid=None):
    try:
        wlan.active(True)
    except Exception:
        pass
    _apply_radio()
    if only_ssid:
        p = profile_for(only_ssid)
        targets = [p] if p else [{"ssid": only_ssid, "pass": ""}]
    else:
        if wlan.isconnected():
            return True
        profiles = wifi_profiles()
        if not profiles:
            print("WIFI no saved networks")
            return False
        avail = None
        try:
            nets = scan_list()
            avail = {n["ssid"]: n["rssi"] for n in nets}
        except Exception as e:
            print("wifi pre-scan err", repr(e))
        if avail is not None:
            targets = [p for p in profiles if p["ssid"] in avail]
            if not targets:
                print("WIFI no saved network in range")
                return False
            i = 1
            while i < len(targets):
                cur = targets[i]
                cur_r = avail.get(cur["ssid"], -999)
                j = i - 1
                while j >= 0 and avail.get(targets[j]["ssid"], -999) < cur_r:
                    targets[j + 1] = targets[j]
                    j -= 1
                targets[j + 1] = cur
                i += 1
        else:
            targets = profiles
    for p in targets:
        ssid = p["ssid"]
        pwd = p.get("pass", "")
        try:
            wlan.disconnect()
        except Exception:
            pass
        _sleep_ms(150)
        _feed()
        try:
            if pwd:
                wlan.connect(ssid, pwd)
            else:
                wlan.connect(ssid)
        except Exception as e:
            print("wifi connect err", ssid, repr(e))
        t0 = ticks_ms()
        while ticks_diff(ticks_ms(), t0) < timeout_ms:
            _feed()
            if wlan.isconnected():
                try:
                    ip = wlan.ifconfig()[0]
                except Exception:
                    ip = "?"
                print("WIFI OK", ssid, ip)
                return True
            _sleep_ms(200)
        print("WIFI retry fail", ssid)
    try:
        wlan.disconnect()
    except Exception:
        pass
    return False


# ------------------------------------------------------------------ setup AP + captive portal
def _rand_bytes(n):
    try:
        b = os.urandom(n)
        if b is not None and len(b) >= n:
            return bytes(b)[:n]
    except Exception:
        pass
    # Non-crypto fallback only if os.urandom is unavailable; ESP32 has os.urandom.
    out = bytearray()
    seed = ticks_ms() & 0x7fffffff
    for i in range(n):
        seed = (seed * 1103515245 + 12345 + i * 97) & 0x7fffffff
        out.append((seed >> 16) & 0xFF)
    return bytes(out)


def _rand_chars(alphabet, n):
    out = []
    alen = len(alphabet)
    for b in _rand_bytes(n):
        out.append(alphabet[b % alen])
    return "".join(out)


def _new_token():
    out = []
    for b in _rand_bytes(16):
        out.append(_HEX_CHARS[b >> 4])
        out.append(_HEX_CHARS[b & 15])
    return "".join(out)


def _new_setup_session():
    global _ap_password, _setup_pin, _ap_key, _sessions
    global _pin_fails, _pin_lock_until
    _ap_password = _rand_chars(_RAND_CHARS, AP_PASS_LEN)
    digits = []
    for b in _rand_bytes(PIN_LEN):
        digits.append(str(b % 10))
    _setup_pin = "".join(digits)
    _sessions = []
    _pin_fails = 0
    _pin_lock_until = 0
    _ap_key = None


def _ensure_setup_secrets():
    if not _ap_password or not _setup_pin:
        _new_setup_session()


def _show_setup_screen():
    try:
        import screen
        screen.show_setup(AP_SSID, _ap_password, _setup_pin, AP_IP)
    except Exception as e:
        print("SETUP screen err", repr(e))


def _start_ap():
    global _ap_key
    _ensure_setup_secrets()
    key = (AP_SSID, _ap_password, AP_IP)
    active_ok = False
    try:
        active_ok = ap.active() and ap.ifconfig()[0] == AP_IP
    except Exception:
        active_ok = False
    if active_ok and _ap_key == key:
        print("SETUP AP", AP_SSID, "WPA2 http://%s/" % AP_IP)
        return True
    if active_ok:
        try:
            ap.active(False)
        except Exception:
            pass
        _sleep_ms(150)
    try:
        ap.active(True)
    except Exception as e:
        print("ap active err", repr(e))
    auth = getattr(network, "AUTH_WPA2_PSK", 0)
    if not auth:
        auth = getattr(network, "AUTH_WPA_WPA2_PSK", 0)
    if not auth:
        auth = getattr(network, "AUTH_WPA_PSK", 3)
    configured = False
    try:
        ap.config(essid=AP_SSID, authmode=auth, password=_ap_password, channel=6)
        configured = True
    except Exception as e:
        print("ap config err", repr(e))
    if not configured:
        try:
            ap.config(essid=AP_SSID, authmode=auth, password=_ap_password)
            configured = True
        except Exception as e:
            print("ap config err", repr(e))
    if not configured:
        # Fail closed: never fall back to an open setup AP.
        _stop_ap()
        return False
    try:
        ap.config(txpower=TX_POWER)
    except Exception:
        pass
    try:
        ap.ifconfig((AP_IP, "255.255.255.0", AP_IP, AP_IP))
    except Exception:
        pass
    t0 = ticks_ms()
    while ticks_diff(ticks_ms(), t0) < 3000:
        try:
            if ap.ifconfig()[0] == AP_IP:
                break
        except Exception:
            pass
        _sleep_ms(100)
    _ap_key = key
    print("SETUP AP", AP_SSID, "WPA2 http://%s/" % AP_IP)
    _show_setup_screen()
    return True


def _stop_ap():
    global _ap_key
    _ap_key = None
    try:
        ap.active(False)
    except Exception:
        pass


def _ip_bytes():
    try:
        parts = AP_IP.split(".")
        if len(parts) == 4:
            return bytes([int(parts[0]), int(parts[1]), int(parts[2]), int(parts[3])])
    except Exception:
        pass
    return b"\xc0\xa8\x04\x01"


def _esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&#39;"))


def _validate_profile(ssid, pwd):
    if not ssid or not ssid.strip():
        return "请填写 WiFi 名称（SSID）"
    if "\x00" in ssid or "\x00" in pwd:
        return "名称或密码包含非法字符"
    try:
        if len(ssid.encode("utf-8")) > 32:
            return "WiFi 名称太长了（最多 32 字节）"
        if len(pwd.encode("utf-8")) > 64:
            return "密码太长了（最多 64 字节）"
    except Exception:
        return "名称或密码编码异常"
    return ""


def _hexval(c):
    if 48 <= c <= 57:
        return c - 48
    if 65 <= c <= 70:
        return c - 55
    if 97 <= c <= 102:
        return c - 87
    return -1


def _pct_decode(b):
    out = bytearray()
    i = 0
    n = len(b)
    while i < n:
        c = b[i]
        if c == 37 and i + 2 < n:
            h1 = _hexval(b[i + 1])
            h2 = _hexval(b[i + 2])
            if h1 >= 0 and h2 >= 0:
                out.append((h1 << 4) | h2)
                i += 3
                continue
        if c == 43:
            out.append(32)
        else:
            out.append(c)
        i += 1
    try:
        return bytes(out).decode("utf-8")
    except Exception:
        return bytes(out).decode("utf-8", "ignore")


def _parse_form(body):
    fields = {}
    for part in body.split(b"&"):
        if not part:
            continue
        k, _eq, v = part.partition(b"=")
        fields[_pct_decode(k)] = _pct_decode(v)
    return fields


def _recv_request(conn):
    conn.settimeout(1.5)
    data = b""
    while b"\r\n\r\n" not in data:
        if len(data) > 4096:
            return None
        try:
            c = conn.recv(512)
        except OSError:
            break
        if not c:
            break
        data += c
    if b"\r\n\r\n" not in data:
        return None
    head, _sep, body = data.partition(b"\r\n\r\n")
    lines = head.split(b"\r\n")
    req_line = lines[0].decode("utf-8", "ignore") if lines else ""
    clen = 0
    cookie = ""
    for ln in lines[1:]:
        low = ln.lower()
        if low.startswith(b"content-length:"):
            try:
                clen = int(ln.split(b":", 1)[1].strip())
            except Exception:
                clen = 0
        elif low.startswith(b"cookie:"):
            cookie = ln.split(b":", 1)[1].strip().decode("utf-8", "ignore")
    while len(body) < clen and len(body) < 2048:
        try:
            c = conn.recv(512)
        except OSError:
            break
        if not c:
            break
        body += c
    return req_line, cookie, body[:clen] if clen > 0 else b""


def _send(conn, data):
    mv = memoryview(data)
    while len(mv):
        _feed()
        k = conn.send(mv)
        if not k:
            break
        mv = mv[k:]


def _reply(conn, status, ctype, body, extra=""):
    if isinstance(body, str):
        body = body.encode("utf-8")
    head = ("HTTP/1.1 %s\r\nContent-Type: %s\r\nContent-Length: %d\r\n"
            "Connection: close\r\nCache-Control: no-store\r\n%s\r\n"
            % (status, ctype, len(body), extra))
    try:
        _send(conn, head.encode("utf-8") + body)
    except Exception:
        pass


def _cookie_token(cookie):
    for part in (cookie or "").split(";"):
        k, sep, v = part.strip().partition("=")
        if sep and k.strip() == "qsetup":
            return v.strip()
    return ""


def _authed(cookie):
    tok = _cookie_token(cookie)
    return bool(tok) and tok in _sessions


def _add_session():
    tok = _new_token()
    _sessions.append(tok)
    while len(_sessions) > SESSION_MAX:
        _sessions.pop(0)
    return tok


def _pin_lock_left():
    global _pin_fails, _pin_lock_until
    if not _pin_lock_until:
        return 0
    now = ticks_ms()
    if ticks_diff(now, _pin_lock_until) < 0:
        return (ticks_diff(_pin_lock_until, now) + 999) // 1000
    _pin_lock_until = 0
    _pin_fails = 0
    return 0


def _try_login(pin):
    global _pin_fails, _pin_lock_until
    left = _pin_lock_left()
    if left:
        return None, "尝试次数过多，请 %d 秒后再试" % left
    if (pin or "").strip() == _setup_pin:
        _pin_fails = 0
        _pin_lock_until = 0
        return _add_session(), ""
    _pin_fails += 1
    if _pin_fails >= PIN_MAX_FAILS:
        _pin_lock_until = ticks_ms() + PIN_LOCK_MS
        _pin_fails = 0
        return None, "PIN 连续错误，已锁定 %d 秒" % (PIN_LOCK_MS // 1000)
    return None, "PIN 不正确，还可以再试 %d 次" % (PIN_MAX_FAILS - _pin_fails)


def _saved_html():
    items = wifi_profiles()
    if not items:
        return '<p class="tip">还没有保存的网络</p>'
    out = []
    for p in items:
        s = _esc(p["ssid"])
        out.append(
            '<form method="POST" action="/forget" class="saved-row" '
            'onsubmit="return confirm(\'删除这个 WiFi？\')">'
            '<span>' + s + '</span>'
            '<input type="hidden" name="ssid" value="' + s + '">'
            '<button type="submit" class="del">删除</button></form>')
    return "".join(out)


def _login_page(msg="", locked=0):
    msg_html = ('<div class="msg">' + _esc(msg) + '</div>') if msg else ''
    dis = ' disabled' if locked else ''
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>小千千配网 · PIN</title><style>'
        '*{box-sizing:border-box}body{margin:0;background:#f4f6fb;color:#1f2937;'
        'font-family:system-ui,-apple-system,"Segoe UI",sans-serif}'
        '.wrap{max-width:420px;margin:0 auto;padding:18px}'
        '.card{background:#fff;border-radius:16px;padding:20px;box-shadow:0 4px 18px rgba(0,0,0,.08)}'
        'h1{font-size:21px;margin:0 0 8px}'
        '.tip{font-size:13px;line-height:1.7;color:#6b7280;margin:6px 0}'
        '.msg{background:#fff7e6;color:#8a4b00;border-radius:10px;padding:9px 11px;'
        'font-size:13px;margin:10px 0;white-space:pre-wrap}'
        'label{display:block;font-size:13px;color:#374151;margin:12px 0 4px}'
        'input[type=password],input[type=text]{width:100%;padding:12px;border:1px solid #d1d5db;'
        'border-radius:10px;font-size:22px;letter-spacing:6px;text-align:center;outline:none}'
        'button{border:0;border-radius:10px;padding:12px 14px;font-size:15px;'
        'background:#4f46e5;color:#fff;margin-top:14px;width:100%}'
        'button[disabled]{opacity:.5}'
        '</style></head><body><div class="wrap"><div class="card">'
        '<h1>小千千 · 配网验证</h1>'
        '<p class="tip">请输入板子屏幕上显示的 <b>6 位 PIN</b> 后再配置网络。'
        '配网热点密码同样显示在板子屏幕上。</p>'
        + msg_html +
        '<form method="POST" action="/login" autocomplete="off">'
        '<label for="pin">配网 PIN</label>'
        '<input id="pin" name="pin" type="password" inputmode="numeric" pattern="[0-9]*" '
        'maxlength="6" autocomplete="off" required autofocus' + dis + '>'
        '<button type="submit"' + dis + '>验证</button>'
        '</form></div></div></body></html>'
    )


def _prov_page(msg):
    msg_html = ('<div class="msg">' + _esc(msg) + '</div>') if msg else ''
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>小千千配网</title><style>'
        '*{box-sizing:border-box}body{margin:0;background:#f4f6fb;color:#1f2937;'
        'font-family:system-ui,-apple-system,"Segoe UI",sans-serif}'
        '.wrap{max-width:460px;margin:0 auto;padding:18px}'
        '.card{background:#fff;border-radius:16px;padding:18px;box-shadow:0 4px 18px rgba(0,0,0,.08)}'
        'h1{font-size:21px;margin:0 0 6px}h2{font-size:15px;margin:18px 0 8px}'
        '.tip{font-size:13px;line-height:1.6;color:#6b7280;margin:6px 0}'
        '.msg{background:#fff7e6;color:#8a4b00;border-radius:10px;padding:9px 11px;'
        'font-size:13px;margin:10px 0;white-space:pre-wrap}'
        'label{display:block;font-size:13px;color:#374151;margin:10px 0 4px}'
        'input[type=text],input[type=password]{width:100%;padding:11px 12px;'
        'border:1px solid #d1d5db;border-radius:10px;font-size:16px;outline:none}'
        'button{border:0;border-radius:10px;padding:11px 14px;font-size:15px;'
        'background:#4f46e5;color:#fff;margin-top:12px;width:100%}'
        'button.del{background:#fee2e2;color:#b91c1c;width:auto;margin:0;padding:7px 10px;font-size:13px}'
        'button.scan{background:#eef2ff;color:#3730a3}'
        '.saved-row{display:flex;align-items:center;justify-content:space-between;gap:8px;'
        'background:#f9fafb;border-radius:10px;padding:8px 10px;margin:6px 0;font-size:14px}'
        '.saved-row span{word-break:break-all}'
        '.nets{display:flex;flex-direction:column;gap:6px;margin-top:8px}'
        '.net{background:#f3f4f6;color:#111827;text-align:left;font-size:14px;padding:9px 11px;margin:0}'
        '.chk{display:flex;align-items:center;gap:6px;color:#6b7280}.chk input{width:auto}'
        '</style></head><body><div class="wrap"><div class="card">'
        '<h1>小千千 · WiFi 配网</h1>'
        '<p class="tip">当前连接的是配网热点 <b>' + _esc(AP_SSID) + '</b>（WPA2 密码与 PIN 显示在板子屏幕）。'
        '选择要连接的 WiFi，保存后板子会自动连接并离开配网模式。</p>'
        + msg_html +
        '<h2>已保存的网络</h2>' + _saved_html() +
        '<h2>添加 / 更新 WiFi</h2>'
        '<form method="POST" action="/save" autocomplete="off">'
        '<label for="ssid">WiFi 名称（SSID）</label>'
        '<input id="ssid" name="ssid" type="text" maxlength="32" required>'
        '<label for="pass">密码（开放网络留空）</label>'
        '<input id="pass" name="pass" type="password" maxlength="64">'
        '<label class="chk"><input type="checkbox" '
        'onclick="var p=document.getElementById(\'pass\');p.type=this.checked?\'text\':\'password\'"> 显示密码</label>'
        '<button type="submit">保存并连接</button></form>'
        '<h2>附近的 WiFi</h2>'
        '<button type="button" class="scan" onclick="scanNets()">扫描附近 WiFi</button>'
        '<div id="nets" class="nets"></div>'
        '<p class="tip">保存后如果密码错误或热点未打开，板子会重新开启配网热点；'
        '重新连接后刷新本页即可看到原因。</p>'
        '</div></div><script>'
        'function scanNets(){var box=document.getElementById("nets");box.textContent="扫描中...";'
        'fetch("/scan").then(function(r){return r.json();}).then(function(j){'
        'box.textContent="";var ns=j.nets||[];if(!ns.length){box.textContent="没有扫描到 WiFi";return;}'
        'for(var i=0;i<ns.length;i++){var b=document.createElement("button");'
        'b.type="button";b.className="net";b.textContent=ns[i].ssid+"  "+ns[i].rssi+" dBm";'
        'b.setAttribute("data-ssid",ns[i].ssid);b.onclick=function(){'
        'document.getElementById("ssid").value=this.getAttribute("data-ssid");'
        'document.getElementById("pass").focus();};box.appendChild(b);}'
        '}).catch(function(){box.textContent="扫描失败，请重试";});}'
        '</script></body></html>'
    )


def _prov_saved_page(ssid):
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>已保存</title><style>'
        'body{font-family:system-ui,sans-serif;background:#f4f6fb;padding:24px}'
        '.card{max-width:420px;margin:0 auto;background:#fff;border-radius:16px;padding:20px;'
        'box-shadow:0 4px 18px rgba(0,0,0,.08)}h1{font-size:20px}p{font-size:14px;line-height:1.7;color:#4b5563}'
        '</style></head><body><div class="card"><h1>已保存</h1>'
        '<p>正在尝试连接 <b>' + _esc(ssid) + '</b>，请稍等几秒。</p>'
        '<p>连接成功后板子会离开配网热点并自动连接电脑大脑。如果失败，板子会保留 <b>'
        + _esc(AP_SSID) + '</b>（密码与 PIN 不变），重新连上后刷新页面即可查看原因。</p>'
        '</div></body></html>'
    )


def _handle_http(conn, msg):
    req = _recv_request(conn)
    if not req:
        _reply(conn, "400 Bad Request", "text/plain; charset=utf-8", "bad request")
        return None, msg
    line, cookie, body = req
    parts = line.split(" ")
    method = parts[0].upper() if len(parts) > 0 else ""
    target = parts[1] if len(parts) > 1 else "/"
    path = target.split("?", 1)[0]
    authed = _authed(cookie)
    if method == "GET" and path in ("/", "/index.html"):
        if authed:
            _reply(conn, "200 OK", "text/html; charset=utf-8", _prov_page(msg))
        else:
            _reply(conn, "200 OK", "text/html; charset=utf-8", _login_page())
        return None, msg
    if method == "POST" and path == "/login":
        fields = _parse_form(body)
        left = _pin_lock_left()
        if left:
            _reply(conn, "429 Too Many Requests", "text/html; charset=utf-8",
                   _login_page("尝试次数过多，请 %d 秒后再试" % left, left),
                   "Retry-After: %d\r\n" % left)
            return None, msg
        tok, err = _try_login(fields.get("pin", ""))
        if not tok:
            print("SETUP login fail")
            left = _pin_lock_left()
            extra = ("Retry-After: %d\r\n" % left) if left else ""
            _reply(conn, "429 Too Many Requests" if left else "401 Unauthorized",
                   "text/html; charset=utf-8", _login_page(err, left), extra)
            return None, msg
        print("SETUP login ok")
        _reply(conn, "303 See Other", "text/html; charset=utf-8", b"",
               "Location: http://%s/\r\n"
               "Set-Cookie: qsetup=%s; Path=/; HttpOnly; SameSite=Strict\r\n"
               % (AP_IP, tok))
        return None, msg
    if method == "GET" and path == "/favicon.ico":
        _reply(conn, "204 No Content", "image/x-icon", b"")
        return None, msg
    if method == "GET" and path == "/scan":
        if not authed:
            _reply(conn, "401 Unauthorized", "application/json; charset=utf-8",
                   json.dumps({"ok": 0, "err": "请先输入 PIN"}))
            return None, msg
        nets = scan_list()
        _reply(conn, "200 OK", "application/json; charset=utf-8",
               json.dumps({"ok": 1, "nets": nets}))
        return None, msg
    if method == "POST" and path == "/save":
        if not authed:
            _reply(conn, "401 Unauthorized", "text/html; charset=utf-8",
                   _login_page("请先输入 PIN"))
            return None, msg
        fields = _parse_form(body)
        ssid = fields.get("ssid", "")
        pwd = fields.get("pass", "")
        err = _validate_profile(ssid, pwd)
        if err:
            _reply(conn, "400 Bad Request", "text/html; charset=utf-8", _prov_page(err))
            return None, err
        try:
            upsert_profile(ssid, pwd)
        except Exception as e:
            print("wifi save err", repr(e))
            err = "保存失败，请重试"
            _reply(conn, "500 Internal Server Error", "text/html; charset=utf-8", _prov_page(err))
            return None, err
        print("SETUP saved", ssid)
        _reply(conn, "200 OK", "text/html; charset=utf-8", _prov_saved_page(ssid))
        return ssid, "已保存：" + ssid + "，正在连接..."
    if method == "POST" and path == "/forget":
        if not authed:
            _reply(conn, "401 Unauthorized", "text/html; charset=utf-8",
                   _login_page("请先输入 PIN"))
            return None, msg
        fields = _parse_form(body)
        ssid = fields.get("ssid", "")
        if ssid:
            try:
                forget_profile(ssid)
                print("SETUP forget", ssid)
            except Exception as e:
                print("wifi forget err", repr(e))
        _reply(conn, "303 See Other", "text/html; charset=utf-8", b"",
               "Location: http://%s/\r\n" % AP_IP)
        return None, msg
    if method == "GET":
        _reply(conn, "302 Found", "text/html; charset=utf-8", b"",
               "Location: http://%s/\r\n" % AP_IP)
        return None, msg
    _reply(conn, "404 Not Found", "text/plain; charset=utf-8", "not found")
    return None, msg


def _dns_reply(sock, data, addr):
    if not data or len(data) < 12:
        return
    i = 12
    n = len(data)
    ended = False
    while i < n:
        if data[i] == 0:
            i += 1
            ended = True
            break
        if data[i] & 0xC0 == 0xC0:
            i += 2
            ended = True
            break
        i += 1 + data[i]
    if not ended or i + 4 > n:
        return
    qtype = (data[i] << 8) | data[i + 1]
    question = data[12:i + 4]
    txid = data[0:2]
    if qtype == 1:
        ans = b"\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x3c\x00\x04" + _ip_bytes()
        hdr = txid + b"\x81\x80\x00\x01\x00\x01\x00\x00\x00\x00"
        sock.sendto(hdr + question + ans, addr)
    else:
        hdr = txid + b"\x81\x80\x00\x01\x00\x00\x00\x00\x00\x00"
        sock.sendto(hdr + question, addr)


def _open_prov_sockets():
    hs = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    ds = None
    try:
        try:
            hs.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        except Exception:
            pass
        hs.bind(("0.0.0.0", 80))
        hs.listen(2)
        hs.settimeout(0.2)
        ds = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            ds.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        except Exception:
            pass
        ds.bind(("0.0.0.0", 53))
        ds.settimeout(0.2)
        return hs, ds
    except Exception:
        _close_sock(hs)
        _close_sock(ds)
        raise


def _close_sock(s):
    if s is not None:
        try:
            s.close()
        except Exception:
            pass


def _serve_prov(http_sock, dns_sock, msg):
    last_retry = ticks_ms()
    while True:
        _feed()
        conn = None
        try:
            conn, _addr = http_sock.accept()
        except OSError:
            conn = None
        if conn is not None:
            pending = None
            try:
                conn.settimeout(2.0)
                pending, msg = _handle_http(conn, msg)
            except Exception as e:
                print("SETUP http err", repr(e))
            finally:
                _close_sock(conn)
            if pending:
                return pending, msg
        try:
            data, addr = dns_sock.recvfrom(256)
        except OSError:
            data = None
        if data:
            try:
                _dns_reply(dns_sock, data, addr)
            except Exception as e:
                print("SETUP dns err", repr(e))
        if ticks_diff(ticks_ms(), last_retry) >= RETRY_MS:
            last_retry = ticks_ms()
            known = [p["ssid"] for p in wifi_profiles()]
            if known:
                found = ""
                for n in scan_list():
                    if n["ssid"] in known:
                        found = n["ssid"]
                        break
                if found:
                    print("SETUP auto retry", found)
                    return found, msg


def provision(feed=None):
    """Serve SoftAP setup page until a saved WiFi connects successfully."""
    if feed is not None:
        set_feed(feed)
    _new_setup_session()
    msg = ""
    while True:
        _feed()
        if not _start_ap():
            _sleep_ms(500)
            continue
        try:
            hs, ds = _open_prov_sockets()
        except Exception as e:
            print("SETUP socket err", repr(e))
            _sleep_ms(500)
            continue
        pending = None
        try:
            pending, msg = _serve_prov(hs, ds, msg)
        finally:
            _close_sock(hs)
            _close_sock(ds)
        if pending:
            _sleep_ms(250)   # let the HTTP response reach the phone before retrying
            print("SETUP connect", pending)
            if connect(timeout_ms=CONNECT_TIMEOUT_MS, only_ssid=pending):
                _stop_ap()
                print("SETUP done", pending)
                return True
            msg = "连接失败：%s（请确认热点已打开、密码正确、信号足够强）" % pending
        _sleep_ms(300)
