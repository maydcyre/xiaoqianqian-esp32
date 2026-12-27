# -*- coding: utf-8 -*-
"""Affection/mood value (0-100) for 小千千 (D2).

Stored in mood.json as {"mood": int, "date": "YYYY-MM-DD"}. Mood drifts back
toward the default 60 by 8 points per elapsed day (favor cools, sulking fades).
Brain bumps it on interactions (chat +1, weather +1, ledger record +2,
praise +2, insult -5) and injects mood.hint() into the LLM system prompt;
the board screen shows it as a bar plus idle facial expression.
"""
import datetime
import json
import os
import threading
import time
from pathlib import Path

_DATA_DIR = Path(os.environ.get("QIANQIAN_DATA_DIR") or Path(__file__).resolve().parent)
_DATA_DIR.mkdir(parents=True, exist_ok=True)
DATA = _DATA_DIR / "mood.json"
_lock = threading.Lock()
DEFAULT = 60
DECAY_PER_DAY = 8
_val = None
_date = ""

MOOD_HINTS = {
    "生气": ("当前心情：生气（好感度{v}/100）。你在生闷气，回答必须简短、冷淡、带点赌气，"
             "最多一句话；不要笑、不要热情、不要主动关心，但不要辱骂或威胁。"),
    "普通": "当前心情：平静（好感度{v}/100）。保持平常的傲娇大小姐语气，嘴硬心软。",
    "开心": ("当前心情：开心（好感度{v}/100）。心情很好，傲娇里带着藏不住的开心，"
             "语气更软、更亲近一点，但别肉麻。"),
}


def _today():
    return time.strftime("%Y-%m-%d")


def _load():
    try:
        obj = json.loads(DATA.read_text(encoding="utf-8"))
        if isinstance(obj, dict):
            v = int(obj.get("mood", DEFAULT))
            d = str(obj.get("date", "") or "")
        else:
            v, d = int(obj), ""
        return max(0, min(100, v)), d
    except Exception:
        return DEFAULT, ""


def _save(v, d):
    data = json.dumps({"mood": v, "date": d}, ensure_ascii=False)
    tmp = DATA.with_name(DATA.name + ".tmp")
    try:
        tmp.write_text(data, encoding="utf-8")
        tmp.replace(DATA)
    except OSError:
        try:
            DATA.write_text(data, encoding="utf-8")
        except OSError:
            pass
        try:
            tmp.unlink()
        except OSError:
            pass


def _days_between(old, new):
    try:
        a = datetime.date(int(old[:4]), int(old[5:7]), int(old[8:10]))
        b = datetime.date(int(new[:4]), int(new[5:7]), int(new[8:10]))
        return (b - a).days
    except Exception:
        return 0


def _decay(v, old_date, today):
    if not old_date or old_date >= today:
        return v
    days = _days_between(old_date, today)
    if days <= 0:
        return v
    step = min(30, days * DECAY_PER_DAY)
    if v > DEFAULT:
        return max(DEFAULT, v - step)
    if v < DEFAULT:
        return min(DEFAULT, v + step)
    return v


def _ensure_locked():
    global _val, _date
    if _val is None:
        _val, _date = _load()
    today = _today()
    if _date != today:
        nv = _decay(_val, _date, today)
        _val = nv
        _date = today
        _save(nv, today)


def get():
    with _lock:
        _ensure_locked()
        return _val


def add(delta):
    global _val
    with _lock:
        _ensure_locked()
        nv = max(0, min(100, _val + int(delta)))
        if nv != _val:
            _val = nv
            _save(nv, _date)
        return _val


def level(v=None):
    if v is None:
        v = get()
    if v < 30:
        return "生气"
    if v >= 70:
        return "开心"
    return "普通"


def hint():
    v = get()
    return MOOD_HINTS[level(v)].format(v=v)
