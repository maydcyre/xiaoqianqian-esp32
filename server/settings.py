# -*- coding: utf-8 -*-
"""Persisted runtime settings for 小千千 (city etc.), editable from the web or by voice."""
import json
import os
import threading
from pathlib import Path

_DATA_DIR = Path(os.environ.get("QIANQIAN_DATA_DIR") or Path(__file__).resolve().parent)
_DATA_DIR.mkdir(parents=True, exist_ok=True)
DATA = _DATA_DIR / "settings.json"
_lock = threading.Lock()
DEFAULTS = {"city": "唐山", "voice": "Cherry", "music_dir": "",
            "auto_chat": "1", "auto_chat_minutes": "20"}


def _load():
    out = dict(DEFAULTS)
    try:
        obj = json.loads(DATA.read_text(encoding="utf-8"))
        if isinstance(obj, dict):
            for k in DEFAULTS:
                v = obj.get(k)
                if isinstance(v, str) and v.strip():
                    out[k] = v.strip()
    except Exception:
        pass
    return out


def _save(d):
    data = json.dumps(d, ensure_ascii=False, indent=1)
    tmp = DATA.with_name(DATA.name + ".tmp")
    try:
        tmp.write_text(data, encoding="utf-8")
        tmp.replace(DATA)
    except OSError:
        # Windows: AV/indexer holding target open makes os.replace fail
        DATA.write_text(data, encoding="utf-8")
        try:
            tmp.unlink()
        except OSError:
            pass


def get_all():
    with _lock:
        return _load()


def get_city():
    return get_all()["city"]


def set_city(city):
    city = str(city or "").strip()
    if not city:
        return None
    with _lock:
        d = _load()
        d["city"] = city[:16]
        _save(d)
        return d["city"]


def set_voice(voice):
    voice = str(voice or "").strip()
    if not voice:
        return None
    with _lock:
        d = _load()
        d["voice"] = voice
        _save(d)
        return d["voice"]


def get_music_dir():
    return get_all().get("music_dir", "")


def set_music_dir(path):
    path = str(path or "").strip()[:300]
    with _lock:
        d = _load()
        d["music_dir"] = path
        _save(d)
        return path


def get_auto_chat():
    d = get_all()
    enabled = str(d.get("auto_chat", "1")).strip().lower() not in ("0", "false", "off", "no")
    try:
        minutes = int(round(float(d.get("auto_chat_minutes", "20"))))
    except (TypeError, ValueError):
        minutes = 20
    return {"enabled": enabled, "minutes": max(1, min(180, minutes))}


def set_auto_chat(enabled=None, minutes=None):
    with _lock:
        d = _load()
        if enabled is not None:
            d["auto_chat"] = "1" if bool(enabled) else "0"
        if minutes is not None:
            try:
                n = int(round(float(minutes)))
            except (TypeError, ValueError):
                raise ValueError("自主聊天间隔需要 1–180 分钟")
            if n < 1 or n > 180:
                raise ValueError("自主聊天间隔需要 1–180 分钟")
            d["auto_chat_minutes"] = str(n)
        _save(d)
    return get_auto_chat()
