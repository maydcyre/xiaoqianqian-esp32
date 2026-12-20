# -*- coding: utf-8 -*-
"""E2 route planning for 小千千 via Amap (高德) Web Service API.

Needs a Web服务 Key in server/.env (AMAP_KEY). Missing key, bad address,
no route and network errors all return a speakable Chinese fallback instead
of raising, so the brain never returns 500 or silence.
"""
import copy
import os
import re
import threading
import time

import requests

GEO_URL = "https://restapi.amap.com/v3/geocode/geo"
DRIVING_URL = "https://restapi.amap.com/v3/direction/driving"
TRANSIT_URL = "https://restapi.amap.com/v3/direction/transit/integrated"
WALKING_URL = "https://restapi.amap.com/v3/direction/walking"

HTTP = requests.Session()
TIMEOUT = 8
TTL = 600
_CACHE_MAX = 128
_cache = {}
_cache_lock = threading.Lock()

NO_KEY_LINE = "本小姐没带地图，你先把高德 Key 配好再来问我。"
BAD_KEY_LINE = "本小姐的地图 Key 好像不太对，检查一下配置再来问我吧。"
NET_FAIL_LINES = ("高德那边没连上，本小姐查不到路线，等会儿再试试。",
                  "地图服务开小差了，过会儿再问本小姐吧。")
NO_ROUTE_LINES = ("这条路线高德没规划出来，换个出行方式或者地点试试。",
                  "高德说没找到能走的路，换个说法再问问。")
ADDR_FAIL_LINE = "本小姐没找到「%s」这个地方，换个说法再试试。"
NOT_NAV_LINE = "本小姐没听懂要去哪儿，可以说从哪到哪儿怎么走。"

_LEAD_WORDS = (
    "小千千", "千问千问", "请问一下", "请问", "麻烦你", "麻烦",
    "帮我查一下", "帮我查查", "帮我看看", "帮我", "帮忙",
    "给我查一下", "给我", "替我", "我想知道", "我想问一下", "我想问",
    "告诉我", "你告诉我", "你能告诉我", "查一下", "查查", "看一下", "看看", "问一下",
)
_BLOCK_WORDS = (
    "提醒", "闹钟", "番茄钟", "账本", "记账", "查账", "花了多少", "今天花", "记一笔",
    "记忆", "忘掉", "记住", "你记得", "天气", "下雨", "带伞", "温度", "几号", "星期几",
    "几点", "日历", "月历", "报时", "城市改", "改城市", "切换", "我在哪", "我在哪个",
    "旅游", "去哪玩", "去哪旅游", "游玩", "放歌", "放首歌", "听歌", "下一首", "换一首",
    "切歌", "开灯", "关灯", "睡觉", "晚安", "醒醒", "起床", "音量", "大声点", "小声点",
    "生日", "纪念日", "猜拳", "猜数字", "睡前故事", "笑话", "新闻", "热搜", "头条",
    "股价", "股票", "大盘", "指数", "金价", "汇率", "比特币", "油价", "搜索", "搜一下",
    "搜一搜", "百度一下", "上网查", "联网查", "原神", "救世主", "月球", "自由一点",
    "不玩了", "打卡", "花了",
)
_TAIL_WORDS = (
    "怎么走", "怎么去", "怎样走", "怎样去", "如何走", "怎么坐车", "什么路线", "路线",
    "多长时间", "多少公里", "要多久", "需要多久", "得多久", "用多久",
    "多远", "多久", "多长", "几公里", "多少米", "几分钟",
    "开车", "驾车", "自驾", "打车", "坐公交", "公交车", "公交", "坐地铁", "地铁",
    "步行", "走路", "徒步", "骑车", "骑行", "自行车", "单车",
)
_MODE_MAP = (
    ("walking", "骑行", ("骑车", "骑行", "自行车", "单车")),
    ("walking", "步行", ("步行", "走路", "徒步", "走着去")),
    ("transit", "坐公交", ("坐公交", "公交车", "公交", "地铁", "坐地铁", "坐车", "乘车", "大巴", "公共交通")),
    ("driving", "驾车", ("开车", "驾车", "自驾", "打车", "驾车去", "开车去")),
)
_DST_FILLERS = ("大概", "大约", "需要", "可以", "有多", "约", "要", "得", "用", "能", "有", "是")
_SRC_BAD = ("了", "着", "过", "在", "去", "来", "要", "会", "能", "把", "被", "让")
_VAGUE_PLACES = {"这里", "那里", "这儿", "那儿", "这边", "那边", "这", "那"}

_HOME_WORDS = ("家", "家里", "我家", "家门口", "家附近", "住处")
_GENERIC_PLACES = {
    "公司", "单位", "学校", "学院", "大学", "校区", "宿舍", "火车站", "高铁站", "汽车站",
    "机场", "地铁站", "公交站", "医院", "公园", "广场", "商场", "超市", "市场", "酒店",
    "饭店", "银行", "图书馆", "体育馆", "体育场", "博物馆", "电影院", "餐厅", "小区", "附近",
}
_LOCAL_SUFFIXES = (
    "公司", "学校", "学院", "大学", "校区", "宿舍", "火车站", "高铁站", "汽车站", "机场",
    "地铁站", "公园", "广场", "商场", "超市", "市场", "酒店", "饭店", "银行", "图书馆",
    "体育馆", "体育场", "博物馆", "电影院", "餐厅", "小区", "大厦",
)


class AmapError(RuntimeError):
    def __init__(self, info):
        self.info = str(info or "AMAP_ERROR")
        super().__init__("Amap error: " + self.info)


def api_key():
    return (os.environ.get("AMAP_KEY") or "").strip()


def _s(v):
    if isinstance(v, (list, tuple, dict)):
        return ""
    return "" if v is None else str(v).strip()


def _scrub(text):
    s = str(text or "")
    key = api_key()
    if key:
        s = s.replace(key, "***")
    s = re.sub(r"(?i)(key=)[^&\s\"']+", r"\1***", s)
    return s[:200]


def scrub_error(text):
    return _scrub(text)


def _get_json(url, params):
    try:
        r = HTTP.get(url, params=params, timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        raise RuntimeError(_scrub("%s: %s" % (type(e).__name__, e))) from None


def _amap_get(url, params, key):
    p = dict(params)
    p["key"] = key
    p["output"] = "JSON"
    data = _get_json(url, p)
    if not isinstance(data, dict):
        raise AmapError("BAD_RESPONSE")
    if str(data.get("status")) != "1":
        info = _s(data.get("info")) or ("STATUS_" + _s(data.get("infocode")))
        raise AmapError(info)
    return data


def _cache_get(key):
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if not hit:
            return None
        exp, val = hit
        if exp < now:
            _cache.pop(key, None)
            return None
        return val


def _cache_set(key, val, ttl=TTL):
    now = time.time()
    with _cache_lock:
        if len(_cache) >= _CACHE_MAX and key not in _cache:
            for k in sorted(_cache, key=lambda x: _cache[x][0])[: max(1, _CACHE_MAX // 4)]:
                _cache.pop(k, None)
        _cache[key] = (now + ttl, val)


def clear_cache():
    with _cache_lock:
        _cache.clear()


def _strip_lead(text):
    s = re.sub(r"^[\s，,、。！？!?；;：:]+", "", (text or "").strip())
    changed = True
    while changed and s:
        changed = False
        for w in sorted(_LEAD_WORDS, key=len, reverse=True):
            if s.startswith(w):
                rest = s[len(w):].lstrip(" ，,、")
                if rest:
                    s = rest
                    changed = True
                break
    return s


def _clean_place(s):
    return re.sub(r"^[\s，,。！？!?、；;：:]+|[\s，,。！？!?、；;：:]+$", "", s or "")


def _detect_mode(tail):
    for mode, label, words in _MODE_MAP:
        if any(w in tail for w in words):
            return mode, label
    return "driving", "驾车"


def parse_route(text):
    """Parse 「从A到B + 怎么走/多远/多久/开车/公交/步行/骑车」 -> dict or None."""
    s = re.sub(r"\s+", "", text or "")
    s = _strip_lead(s)
    if not s or len(s) > 80:
        return None
    if any(w in s for w in _BLOCK_WORDS):
        return None
    has_cong = s.startswith("从")
    body = s[1:] if has_cong else s
    m = re.match(r"^(.+?)到(.+)$", body)
    if not m:
        return None
    src = _clean_place(m.group(1))
    rest = _clean_place(m.group(2))
    if not src or not rest:
        return None
    if not has_cong:
        if src == "我" or any(w in src for w in _SRC_BAD):
            return None
        if "我" in src and src not in ("我家", "我公司", "我学校"):
            return None
    if src in _VAGUE_PLACES:
        return None
    best_i = None
    for w in _TAIL_WORDS:
        i = rest.find(w)
        if i >= 1 and (best_i is None or i < best_i):
            best_i = i
    if best_i is None:
        return None
    dst = _clean_place(rest[:best_i])
    tail = rest[best_i:]
    changed = True
    while changed and dst:
        changed = False
        for f in _DST_FILLERS:
            if dst.endswith(f) and len(dst) > len(f):
                dst = dst[:-len(f)]
                changed = True
                break
    if dst.endswith("去") and len(dst) > 1:
        dst = dst[:-1]
    dst = _clean_place(dst)
    if not src or not dst or len(src) > 24 or len(dst) > 30:
        return None
    if src in _VAGUE_PLACES or dst in _VAGUE_PLACES:
        return None
    mode, label = _detect_mode(tail)
    return {"from": src, "to": dst, "mode": mode, "label": label, "raw": text}


def format_distance(meters):
    try:
        m = max(0, int(round(float(meters or 0))))
    except (TypeError, ValueError):
        m = 0
    if m < 1000:
        return "%d 米" % m
    km = m / 1000.0
    if km < 100:
        s = ("%.1f" % km).rstrip("0").rstrip(".")
    else:
        s = str(int(round(km)))
    return "%s 公里" % s


def format_duration(seconds):
    try:
        s = int(round(float(seconds or 0)))
    except (TypeError, ValueError):
        s = 0
    if s <= 0:
        return "一小会儿"
    if s < 60:
        return "不到 1 分钟"
    mins = (s + 30) // 60
    if mins < 60:
        return "%d 分钟" % mins
    h, m = divmod(mins, 60)
    if m == 0:
        return "%d 小时" % h
    return "%d 小时 %d 分钟" % (h, m)


def _fmt_transit_summary(first_line, transfers):
    if first_line:
        if transfers > 0:
            return "坐%s，换乘%d次" % (first_line, transfers)
        return "坐%s，不用换乘" % first_line
    if transfers > 0:
        return "换乘%d次" % transfers
    return "公交直达"


def format_reply(r):
    if not isinstance(r, dict) or not r.get("ok"):
        return (r or {}).get("reply") or NET_FAIL_LINES[0]
    frm = _s(r.get("from")) or "起点"
    to = _s(r.get("to")) or "终点"
    dist = format_distance(r.get("distance_m"))
    dur = format_duration(r.get("duration_s"))
    mode = r.get("mode")
    label = _s(r.get("label")) or (
        "驾车" if mode == "driving" else ("坐公交" if mode == "transit" else "步行"))
    summary = _s(r.get("summary"))
    if mode == "driving":
        tail = ("，走" + summary) if summary else ""
        return "从%s到%s，%s大约 %s，%s%s。" % (frm, to, label, dist, dur, tail)
    if mode == "transit":
        tail = ("，" + summary) if summary else ""
        return "从%s到%s，%s大约 %s，全程约 %s%s。" % (frm, to, label, dur, dist, tail)
    return "从%s到%s，%s大约 %s，全程 %s。" % (frm, to, label, dur, dist)


def _geocode(name, city, key):
    params = {"address": name}
    if city:
        params["city"] = city
    data = _amap_get(GEO_URL, params, key)
    geos = data.get("geocodes") or []
    if not geos or not isinstance(geos[0], dict):
        return None
    g = geos[0]
    loc = _s(g.get("location")).replace(" ", "")
    if "," not in loc:
        return None
    try:
        lon, lat = [float(x) for x in loc.split(",", 1)]
    except (TypeError, ValueError):
        return None
    city_name = _s(g.get("city")) or _s(g.get("province")) or city or ""
    return {
        "name": _s(g.get("formatted_address")) or name,
        "location": "%.6f,%.6f" % (lon, lat),
        "city": city_name,
        "citycode": _s(g.get("citycode")),
        "adcode": _s(g.get("adcode")),
    }


def _geocode_city(city, key):
    g = _geocode(city, "", key)
    if not g and city and not city.endswith(("市", "县", "区")):
        g = _geocode(city + "市", "", key)
    return g


def _is_local(name):
    if name in _HOME_WORDS or name in _GENERIC_PLACES:
        return True
    if name.endswith("校区"):
        return True
    if name.endswith(("省", "市", "区", "县", "旗", "镇", "村", "乡")):
        return False
    return any(name.endswith(s) for s in _LOCAL_SUFFIXES)


def _resolve_place(name, city, is_origin, key):
    if not name:
        return None
    if name in _HOME_WORDS:
        if city:
            g = _geocode_city(city, key)
            if g:
                return g
        return _geocode(name, city, key)
    if city and _is_local(name):
        g = _geocode(name, city, key)
        if g:
            return g
        g = _geocode(city + name, "", key)
        if g:
            return g
        if is_origin:
            return _geocode_city(city, key)
        return None
    g = _geocode(name, "", key)
    if g:
        return g
    if city and _is_local(name):
        return _geocode(name, city, key)
    return None


def _int(v):
    try:
        return int(float(_s(v) or 0))
    except (TypeError, ValueError):
        return 0


def _clean_text(v, limit=18):
    s = _s(v)
    s = re.split(r"[（(]", s)[0]
    s = re.sub(r"\s+", "", s)
    return s[:limit]


def _parse_driving(data):
    route = data.get("route") or {}
    paths = route.get("paths") or []
    if not paths or not isinstance(paths[0], dict):
        return None
    p = paths[0]
    dist = _int(p.get("distance"))
    dur = _int(p.get("duration"))
    if dist <= 0 and dur <= 0:
        return None
    steps = p.get("steps") or []
    roads = {}
    first_ins = ""
    for st in steps:
        if not isinstance(st, dict):
            continue
        ins = _clean_text(st.get("instruction"))
        if ins and not first_ins:
            first_ins = ins
        road = _clean_text(st.get("road"))
        if road:
            roads[road] = roads.get(road, 0) + max(0, _int(st.get("distance")))
    road_list = [k for k, _ in sorted(roads.items(), key=lambda kv: -kv[1])][:2]
    summary = "、".join(road_list) or first_ins
    return {"distance_m": dist, "duration_s": dur, "roads": road_list, "summary": summary}


def _parse_walking(data):
    route = data.get("route") or {}
    paths = route.get("paths") or []
    if not paths or not isinstance(paths[0], dict):
        return None
    p = paths[0]
    dist = _int(p.get("distance"))
    dur = _int(p.get("duration"))
    if dist <= 0 and dur <= 0:
        return None
    steps = p.get("steps") or []
    roads = {}
    first_ins = ""
    for st in steps:
        if not isinstance(st, dict):
            continue
        ins = _clean_text(st.get("instruction"))
        if ins and not first_ins:
            first_ins = ins
        road = _clean_text(st.get("road"))
        if road:
            roads[road] = roads.get(road, 0) + max(0, _int(st.get("distance")))
    road_list = [k for k, _ in sorted(roads.items(), key=lambda kv: -kv[1])][:2]
    summary = "、".join(road_list) or first_ins
    return {"distance_m": dist, "duration_s": dur, "roads": road_list, "summary": summary}


def _parse_transit(data):
    route = data.get("route") or {}
    transits = route.get("transits") or []
    if not transits or not isinstance(transits[0], dict):
        return None
    t = transits[0]
    dist = _int(t.get("distance")) or _int(route.get("distance"))
    dur = _int(t.get("duration"))
    if not dur:
        cost = _int(t.get("cost"))
        if cost:
            dur = cost * 60 if cost < 120 else cost
    if dist <= 0 and dur <= 0:
        return None
    lines = []
    rides = 0
    for seg in (t.get("segments") or []):
        if not isinstance(seg, dict):
            continue
        bus = seg.get("bus") or {}
        bls = bus.get("buslines") if isinstance(bus, dict) else None
        if not isinstance(bls, list) or not bls:
            continue
        rides += 1
        first = bls[0] if isinstance(bls[0], dict) else {}
        nm = _clean_text(first.get("name"))
        if nm:
            lines.append(nm)
    transfers = max(0, rides - 1)
    first_line = lines[0] if lines else ""
    return {
        "distance_m": dist, "duration_s": dur, "transfers": transfers,
        "first_line": first_line, "lines": lines,
        "summary": _fmt_transit_summary(first_line, transfers),
    }


def _attach_reply(base):
    base["reply"] = format_reply(base)
    return base


def plan_route(text, city=None):
    """Look up a route and return a structured, speakable result dict (never raises)."""
    parsed = parse_route(text)
    if not parsed:
        return {
            "ok": False, "mode": "", "label": "", "from": "", "to": "",
            "distance_m": 0, "duration_s": 0, "summary": "", "transfers": None,
            "first_line": "", "lines": [], "roads": [], "cached": False,
            "err": "not_nav", "reply": NOT_NAV_LINE,
        }
    base = {
        "ok": False, "mode": parsed["mode"], "label": parsed["label"],
        "from": parsed["from"], "to": parsed["to"],
        "distance_m": 0, "duration_s": 0, "summary": "", "transfers": None,
        "first_line": "", "lines": [], "roads": [], "cached": False,
        "err": "", "reply": "",
    }
    key = api_key()
    if not key:
        base["err"] = "no_key"
        base["reply"] = NO_KEY_LINE
        return base
    city = (city or "").strip()
    ckey = ("route", parsed["mode"], parsed["label"], parsed["from"], parsed["to"], city)
    hit = _cache_get(ckey)
    if hit is not None:
        out = copy.deepcopy(hit)
        out["cached"] = True
        return out
    try:
        origin = _resolve_place(parsed["from"], city, True, key)
        if origin is None:
            base["err"] = "address"
            base["reply"] = ADDR_FAIL_LINE % parsed["from"][:12]
            return base
        dest = _resolve_place(parsed["to"], city, False, key)
        if dest is None:
            base["err"] = "address"
            base["reply"] = ADDR_FAIL_LINE % parsed["to"][:12]
            return base
        params = {"origin": origin["location"], "destination": dest["location"]}
        mode = parsed["mode"]
        if mode == "driving":
            data = _amap_get(DRIVING_URL, params, key)
            got = _parse_driving(data)
        elif mode == "transit":
            params["city"] = origin.get("citycode") or origin.get("city") or city
            params["cityd"] = dest.get("citycode") or dest.get("city") or city
            data = _amap_get(TRANSIT_URL, params, key)
            got = _parse_transit(data)
        else:
            data = _amap_get(WALKING_URL, params, key)
            got = _parse_walking(data)
        if not got:
            base["err"] = "no_route"
            base["reply"] = NO_ROUTE_LINES[0]
            return base
        base.update(got)
        base["summary"] = base.get("summary") or parsed["label"]
        base["ok"] = True
        base["err"] = ""
        _attach_reply(base)
        _cache_set(ckey, copy.deepcopy(base))
        return base
    except AmapError as e:
        info = _scrub(e.info)
        if "KEY" in info.upper():
            base["err"] = "bad_key"
            base["reply"] = BAD_KEY_LINE
        else:
            base["err"] = "amap:" + info[:80]
            base["reply"] = NET_FAIL_LINES[0]
        print("[nav] api error %s -> %s" % (base["from"], info), flush=True)
        return base
    except Exception as e:
        msg = _scrub(e)
        base["err"] = msg[:160]
        base["reply"] = NET_FAIL_LINES[0]
        print("[nav] fail %s->%s: %s" % (parsed["from"], parsed["to"], msg[:120]), flush=True)
        return base
