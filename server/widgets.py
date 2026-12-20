# -*- coding: utf-8 -*-
"""Small HUD snapshot for the board screen: clock, weather icon category,
today's ledger total and mood value.

Weather is refreshed in a background thread so /cmd polling never blocks on
Open-Meteo. The board only receives short ASCII/numbers.
"""
import threading
import time

import ledger
import mood
import settings
import weather

_lock = threading.Lock()
_weather = {"cat": "", "city": "", "ts": 0.0}
_REFRESH = 600          # seconds between weather widget refreshes
_RETRY = 30             # loop tick; failed weather retries on the next tick

_SNOW = {71, 73, 75, 77, 85, 86}
_RAIN = {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99}


def _wcat(code):
    try:
        c = int(code)
    except (TypeError, ValueError):
        return "cloud"
    if c in (0, 1):
        return "sun"
    if c in _SNOW:
        return "snow"
    if c in _RAIN:
        return "rain"
    return "cloud"


def refresh_weather(force=False):
    now = time.time()
    city = settings.get_city()
    with _lock:
        fresh = (not force and _weather["cat"] and _weather["city"] == city
                 and now - _weather["ts"] < _REFRESH)
    if fresh:
        return
    cat = ""
    try:
        w = weather.get_weather(city, 0)
        if w:
            cat = _wcat(w.get("code"))
    except Exception as e:
        print("[widgets] weather fail: %r" % (e,), flush=True)
    with _lock:
        if cat:
            _weather["cat"] = cat
            _weather["city"] = city
            _weather["ts"] = now
        elif _weather["city"] != city:
            _weather["cat"] = ""
            _weather["city"] = ""
            _weather["ts"] = 0.0


def _loop():
    while True:
        try:
            refresh_weather()
        except Exception as e:
            print("[widgets] loop err: %r" % (e,), flush=True)
        time.sleep(_RETRY)


def start():
    threading.Thread(target=_loop, daemon=True).start()


def weather_cat():
    with _lock:
        return _weather["cat"]


def snapshot():
    try:
        today = float(ledger.summary().get("today_total", 0))
    except Exception:
        today = 0.0
    with _lock:
        wcat = _weather["cat"]
    return {"clock": time.strftime("%H:%M"), "weather": wcat,
            "today": round(today, 1), "mood": mood.get()}
