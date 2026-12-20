# -*- coding: utf-8 -*-
"""Weather lookup for 小千千 via Open-Meteo (no API key, no registration).

Geocoding pitfall: bare "唐山"/"保定" resolves to small villages elsewhere in
China on Open-Meteo, so queries get a "市" suffix when missing. Results are
cached in memory (geocode 7 days, forecast 30 minutes).
"""
import threading
import time

import requests

HTTP = requests.Session()
GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GEO_TTL = 7 * 24 * 3600
FC_TTL = 30 * 60

WMO_ZH = {
    0: "晴", 1: "晴间多云", 2: "多云", 3: "阴",
    45: "有雾", 48: "有雾",
    51: "小毛毛雨", 53: "毛毛雨", 55: "大毛毛雨",
    56: "冻毛毛雨", 57: "冻毛毛雨",
    61: "小雨", 63: "中雨", 65: "大雨", 66: "冻雨", 67: "冻雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "米雪",
    80: "阵雨", 81: "强阵雨", 82: "暴雨", 85: "阵雪", 86: "强阵雪",
    95: "雷阵雨", 96: "雷阵雨伴冰雹", 99: "雷暴伴冰雹",
}
SNOW_CODES = {71, 73, 75, 77, 85, 86}
RAIN_CODES = {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99}

_cache = {}
_lock = threading.Lock()


def _desc(code):
    try:
        return WMO_ZH.get(int(code), "多云")
    except (TypeError, ValueError):
        return "多云"


def _round1(v):
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return int(round(f)) if abs(f - round(f)) < 0.05 else round(f, 1)


def geocode(name):
    """Return (display_name, lat, lon) or None. Appends 市 to avoid wrong villages."""
    key = str(name or "").strip()
    if not key:
        return None
    now = time.time()
    with _lock:
        hit = _cache.get(("geo", key))
    if hit and now - hit[0] < GEO_TTL:
        return hit[1]
    q = key if key.endswith(("市", "县", "区", "旗", "盟", "州")) else key + "市"
    out = None
    for query in (q, key) if q != key else (q,):
        try:
            r = HTTP.get(GEO_URL, params={"name": query, "count": 8, "language": "zh",
                                          "format": "json"}, timeout=6)
            r.raise_for_status()
            res = r.json().get("results") or []
        except Exception as e:
            print("[weather] geocode fail %r: %r" % (key, e), flush=True)
            return None
        if not res:
            continue
        def rank(x):
            fc = str(x.get("feature_code") or "")
            admin = 1 if fc.startswith(("PPLA", "PPLC", "PPLG", "ADM")) else 0
            exact = 1 if x.get("name") in (q, key) else 0
            return (admin, exact, int(x.get("population") or 0))
        best = max(res, key=rank)
        try:
            out = (str(best.get("name") or key), float(best["latitude"]),
                   float(best["longitude"]))
        except (KeyError, TypeError, ValueError):
            out = None
        break
    with _lock:
        _cache[("geo", key)] = (now, out)
    return out


def forecast(city, days=3):
    loc = geocode(city)
    if not loc:
        return None, None
    disp, lat, lon = loc
    now = time.time()
    fkey = ("fc", round(lat, 2), round(lon, 2))
    with _lock:
        hit = _cache.get(fkey)
    if hit and now - hit[0] < FC_TTL:
        return disp, hit[1]
    try:
        r = HTTP.get(FORECAST_URL, params={
            "latitude": lat, "longitude": lon,
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "current": "temperature_2m,apparent_temperature,weather_code",
            "timezone": "Asia/Shanghai", "forecast_days": days,
        }, timeout=8)
        r.raise_for_status()
        data = r.json()
    except Exception as e:
        print("[weather] forecast fail %r: %r" % (city, e), flush=True)
        return None, None
    with _lock:
        _cache[fkey] = (now, data)
    return disp, data


def get_weather(city, day=0):
    """Structured forecast for one day (0=today, 1=tomorrow, ...) or None."""
    disp, data = forecast(city, days=4)
    if not data:
        return None
    daily = data.get("daily") or {}
    times = daily.get("time") or []
    if not times:
        return None
    day = max(0, min(int(day), len(times) - 1))

    def at(key):
        arr = daily.get(key) or []
        return arr[day] if day < len(arr) else None

    code = at("weather_code")
    try:
        code_i = int(code)
    except (TypeError, ValueError):
        code_i = 2
    prob = at("precipitation_probability_max")
    try:
        prob_i = int(round(float(prob)))
    except (TypeError, ValueError):
        prob_i = 0
    cur = data.get("current") or {}
    try:
        cur_code = int(cur.get("weather_code"))
    except (TypeError, ValueError):
        cur_code = code_i
    snow = code_i in SNOW_CODES
    rain = code_i in RAIN_CODES or (prob_i >= 40 and not snow)
    return {
        "city": disp, "day": day, "date": times[day],
        "desc": _desc(code_i), "code": code_i,
        "tmin": _round1(at("temperature_2m_min")),
        "tmax": _round1(at("temperature_2m_max")),
        "rain_prob": max(0, min(100, prob_i)),
        "rain": bool(rain), "snow": bool(snow),
        "now_temp": _round1(cur.get("temperature_2m")),
        "now_feels": _round1(cur.get("apparent_temperature")),
        "now_desc": _desc(cur_code),
    }
