# -*- coding: utf-8 -*-
"""Timed care reminders for 小千千 (A3 主动关怀 + A4 定时播报).

Stored in reminders.json. Two built-in care tasks (久坐送奶茶 / 下班拦截) plus
custom tasks: daily HH:MM, every N minutes (optional active window), pomodoro
(focus/rest cycles) and one-shot countdowns. brain.py runs pick_due() in a
background thread and pushes the spoken line to the board outbox; the website
and scripts manage tasks over /reminders/*.
"""
import calendar
import datetime as _dt
import json
import os
import random
import re
import threading
import time
from pathlib import Path

try:
    from lunardate import LunarDate as _LunarDate
except Exception:  # optional: lunar dates need the pure-python lunardate package
    _LunarDate = None

_DATA_DIR = Path(os.environ.get("QIANQIAN_DATA_DIR") or Path(__file__).resolve().parent)
_DATA_DIR.mkdir(parents=True, exist_ok=True)
DATA = _DATA_DIR / "reminders.json"
_lock = threading.Lock()

SEDENTARY_ID = "care_sedentary"
OFFWORK_ID = "care_offwork"
BUILTIN_IDS = (SEDENTARY_ID, OFFWORK_ID)

POOLS = {
    "sedentary": [
        "辛苦啦，用户，喝点奶茶吧，别一直坐着。",
        "坐好久啦，起来活动活动，本小姐允许你点杯奶茶。",
        "喂，用户，该起来动一动了，顺便奖励自己一杯奶茶吧。",
    ],
    "offwork": [
        "不许加班啦！用户，赶紧收拾东西回家。",
        "都几点了还在忙？本小姐不许你加班，快回去休息！",
        "下班时间到！用户，再不回家本小姐真的要生气了，哼。",
    ],
    "focus_done": [
        "番茄钟到啦，休息五分钟吧，用户。",
        "这一轮结束啦，起来喝口水，休息一会儿。",
    ],
    "break_done": [
        "休息结束，继续加油吧，用户。",
        "时间到啦，收收心，开始下一个番茄钟。",
    ],
    "water": [
        "该喝口水啦，用户，别等嗓子干了才想起来。",
        "喂，用户，水杯拿起来喝几口，本小姐盯着你呢。",
        "喝口水歇一下吧，用户，身体要紧。",
    ],
    "med": [
        "到点吃药啦，用户，按医嘱别漏了。",
        "用户，吃药时间到了，温水准时服下。",
        "该吃药啦，用户，本小姐提醒过你了哦。",
    ],
    "birthday": [
        "生日快乐，用户！本小姐可一直记着呢。",
        "生日快乐，用户，今天要开开心心的。",
        "生日快乐呀用户，本小姐准你今天任性一点。",
    ],
    "anniversary": [
        "今天是我们的纪念日，用户，本小姐记得清清楚楚。",
        "纪念日快乐，用户，今天特别给你留了位置。",
        "用户，今天这个日子本小姐可没忘，纪念日快乐。",
    ],
    "schedule": [
        "用户，到点啦，你安排的事情别忘了。",
        "时间到了，用户，该去办你定的事了。",
    ],
}

DEFAULT_ONCE_LINE = "时间到啦，用户。"
DEFAULT_POMODORO_TITLE = "番茄钟"
SCREENS = ("", "tea", "angry", "water", "med", "birthday", "anniversary", "schedule")
DAILY_WINDOW = 4 * 3600          # offwork nagging stops 4h after the target
ONCE_EXPIRE = 6 * 3600           # missed one-shot reminders expire after 6h
ANNUAL_WINDOW = 12 * 3600        # yearly reminders still fire later the same day
MAX_ONCE_AHEAD = 730 * 86400

_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


# ---------------------------------------------------------------- helpers
def _clamp_int(v, lo, hi, default):
    try:
        n = int(round(float(v)))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


def _int_in(v, lo, hi):
    """Strict range check for user input; None when invalid or out of range."""
    try:
        n = int(round(float(v)))
    except (TypeError, ValueError):
        return None
    return n if lo <= n <= hi else None


def _clean_text(s, limit):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s[:limit]


def _hhmm(v, strict=True):
    """Return 'HH:MM' or '' when invalid/empty."""
    s = str(v or "").strip()
    if not s:
        return "" if not strict else None
    m = _TIME_RE.match(s)
    if not m:
        return None
    return "%02d:%s" % (int(m.group(1)), m.group(2))


def _today(now=None):
    return time.strftime("%Y-%m-%d", time.localtime(now if now is not None else time.time()))


def _hhmm_now(now):
    return time.strftime("%H:%M", time.localtime(now))


def _ts_today(now, hhmm):
    try:
        h, m = [int(x) for x in hhmm.split(":")]
    except Exception:
        return None
    lt = time.localtime(now)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, h, m, 0, 0, 0, -1))


def _in_window(hhmm, start, end):
    if not start or not end:
        return True
    if start == end:
        return True
    if start < end:
        return start <= hhmm < end
    return hhmm >= start or hhmm < end      # crosses midnight


def _next_window_start(now, start, end):
    if not start or not end or start == end:
        return None
    ts = _ts_today(now, start)
    if ts is None:
        return None
    return ts if now < ts else ts + 86400


def _default_tasks(now):
    lt = time.localtime(now)
    sed = {
        "id": SEDENTARY_ID, "builtin": "sedentary", "kind": "interval",
        "title": "久坐提醒", "message": "辛苦啦，用户，喝点奶茶吧，别一直坐着。",
        "pool": "sedentary", "screen": "tea", "enabled": True,
        "minutes": 60, "start": "09:00", "end": "22:00",
        "next_at": 0, "last_fire": 0,
    }
    off = {
        "id": OFFWORK_ID, "builtin": "offwork", "kind": "daily",
        "title": "下班提醒", "message": "不许加班啦，用户，赶紧收拾东西回家。",
        "pool": "offwork", "screen": "angry", "enabled": True,
        "time": "21:30", "repeat_min": 20,
        "last_fire": 0, "last_date": "", "dismiss_date": "",
    }
    target = _ts_today(now, off["time"])
    if target is not None and now >= target and now - target < DAILY_WINDOW:
        # Fresh install late in the evening: don't nag right away, start tomorrow.
        off["last_date"] = _today(now)
        off["last_fire"] = round(now, 3)
    return [sed, off]


def _annual_date(task, year):
    """Solar date for a yearly task in `year` (Gregorian or lunar)."""
    try:
        month = int(task.get("month"))
        day = int(task.get("day"))
    except (TypeError, ValueError):
        return None
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    if task.get("lunar"):
        if _LunarDate is None:
            return None
        for d in (day, day - 1):
            if d < 1:
                continue
            try:
                obj = _LunarDate(int(year), month, d)
                fn = getattr(obj, "to_solar_date", None)
                sd = fn() if fn else obj.toSolarDate()
                if isinstance(sd, _dt.datetime):
                    sd = sd.date()
                return sd
            except Exception:
                continue
        return None
    maxd = calendar.monthrange(year, month)[1]
    return _dt.date(year, month, min(day, maxd))


def _date_ts(d, hhmm):
    try:
        h, m = [int(x) for x in (hhmm or "09:00").split(":")]
    except Exception:
        h, m = 9, 0
    return time.mktime((d.year, d.month, d.day, h, m, 0, 0, 0, -1))


def annual_next(task, now=None):
    """Next future occurrence of an annual task (for UI / voice description)."""
    now = time.time() if now is None else float(now)
    y = time.localtime(now).tm_year
    hhmm = task.get("time") or "09:00"
    for year in (y, y + 1, y + 2):
        d = _annual_date(task, year)
        if d is None:
            continue
        ts = _date_ts(d, hhmm)
        if ts <= now:
            continue
        lunar = bool(task.get("lunar"))
        label = "%s%d月%d日" % ("农历" if lunar else "", task.get("month") or 0, task.get("day") or 0)
        return {"date": d.isoformat(), "at": round(ts, 3), "text": label,
                "month": d.month, "day": d.day}
    return None


def annual_label(task):
    lunar = bool(task.get("lunar"))
    label = "%s%d月%d日" % ("农历" if lunar else "公历", task.get("month") or 0, task.get("day") or 0)
    return "%s %s" % (label, task.get("time") or "09:00")


def _load_locked():
    now = time.time()
    tasks = []
    try:
        obj = json.loads(DATA.read_text(encoding="utf-8"))
        raw = obj.get("tasks") if isinstance(obj, dict) else obj
        if isinstance(raw, list):
            for t in raw:
                if isinstance(t, dict) and t.get("id") and t.get("kind") in (
                        "daily", "interval", "once", "pomodoro", "annual"):
                    tasks.append(t)
    except Exception:
        tasks = []
    changed = False
    for t in tasks:
        if t.get("kind") == "once" and t.get("fired") and t.get("enabled"):
            t["enabled"] = False
            changed = True
    ids = {t.get("id") for t in tasks}
    for d in _default_tasks(now):
        if d["id"] not in ids:
            tasks.append(d)
            changed = True
    return tasks, changed


def _save_locked(tasks):
    data = json.dumps({"tasks": tasks}, ensure_ascii=False, indent=1)
    tmp = DATA.with_name(DATA.name + ".tmp")
    try:
        tmp.write_text(data, encoding="utf-8")
        tmp.replace(DATA)
    except OSError:
        # Windows: AV/indexer holding the target open makes os.replace fail
        DATA.write_text(data, encoding="utf-8")
        try:
            tmp.unlink()
        except OSError:
            pass


def _public(t):
    out = dict(t)
    out.pop("_phase_fired", None)
    if out.get("kind") == "annual":
        occ = annual_next(out)
        if occ:
            out["next_date"] = occ["date"]
            out["next_at"] = occ["at"]
            out["next_text"] = occ["text"]
    return out


def _new_id(tasks):
    used = {t.get("id") for t in tasks}
    n = len(tasks) + 1
    while True:
        tid = "t%03d" % n
        if tid not in used:
            return tid
        n += 1


# ---------------------------------------------------------------- validation / CRUD
def _clean_title(v, default="提醒"):
    return _clean_text(v, 16) or default


def _clean_screen(v):
    s = str(v or "").strip().lower()
    if s in ("", "none"):
        return ""
    if s not in SCREENS:
        raise ValueError("屏幕表情不对（可用：%s）" % " / ".join(x for x in SCREENS if x))
    return s


def _auto_screen(text, default=""):
    s = str(text or "")
    if any(k in s for k in ("喝水", "喝点水", "水杯", "温水", "多喝", "喝口水")):
        return "water"
    if any(k in s for k in ("吃药", "服药", "用药", "药")):
        return "med"
    return default


def _clean_message(v, default):
    msg = _clean_text(v, 120)
    return msg or default


def _build_task(obj, now):
    if not isinstance(obj, dict):
        raise ValueError("格式不对，需要 JSON")
    kind = str(obj.get("kind") or "").strip().lower()
    if kind not in ("daily", "interval", "once", "pomodoro", "annual"):
        raise ValueError("提醒类型不对（daily / interval / once / pomodoro / annual）")
    msg_in = obj.get("message")
    title_in = obj.get("title")
    raw_screen = obj.get("screen")
    auto_default = "schedule" if kind in ("daily", "interval") else ""
    if str(raw_screen or "").strip():
        screen = _clean_screen(raw_screen)
    elif kind == "annual":
        occ_in = str(obj.get("occasion") or "custom").strip().lower()
        screen = {"birthday": "birthday", "anniversary": "anniversary"}.get(occ_in, "schedule")
    else:
        screen = _auto_screen("%s %s" % (msg_in or "", title_in or ""), auto_default)
    task = {"id": "", "kind": kind, "enabled": bool(obj.get("enabled", True)),
            "title": _clean_title(title_in, DEFAULT_POMODORO_TITLE if kind == "pomodoro" else "提醒"),
            "screen": screen, "last_fire": 0}
    if kind == "once":
        at = obj.get("at")
        try:
            at = float(at) if at is not None and str(at).strip() != "" else None
        except (TypeError, ValueError):
            at = None
        if at is None:
            mins = obj.get("in_minutes")
            secs = obj.get("in_seconds")
            try:
                if mins is not None and str(mins).strip() != "":
                    at = now + float(mins) * 60.0
                elif secs is not None and str(secs).strip() != "":
                    at = now + float(secs)
            except (TypeError, ValueError):
                at = None
        if at is None or at < now + 1 or at > now + MAX_ONCE_AHEAD:
            raise ValueError("倒计时时间不对（1 秒 ~ 730 天）")
        task["title"] = _clean_title(obj.get("title"), "提醒")
        task["message"] = _clean_message(obj.get("message"), DEFAULT_ONCE_LINE)
        task["at"] = round(at, 3)
        task["fired"] = False
    elif kind == "daily":
        hhmm = _hhmm(obj.get("time"))
        if not hhmm:
            raise ValueError("时间格式不对（要 HH:MM，例如 21:30）")
        task["time"] = hhmm
        rep = _int_in(obj.get("repeat_min", 0), 0, 180)
        if rep is None:
            raise ValueError("重复间隔不对（0 ~ 180 分钟）")
        task["repeat_min"] = rep
        task["message"] = _clean_message(obj.get("message"), "到点啦，用户。")
        task["last_date"] = ""
        task["dismiss_date"] = ""
        target = _ts_today(now, hhmm)
        if target is not None and now >= target:
            # Added after today's time has passed: start tomorrow.
            task["last_date"] = _today(now)
            task["last_fire"] = round(now, 3)
    elif kind == "interval":
        mins = _int_in(obj.get("minutes", 60), 1, 1440)
        if not mins:
            raise ValueError("间隔分钟数不对（1 ~ 1440）")
        start = _hhmm(obj.get("start"), strict=False) if str(obj.get("start") or "").strip() else ""
        end = _hhmm(obj.get("end"), strict=False) if str(obj.get("end") or "").strip() else ""
        if start is None or end is None:
            raise ValueError("活跃时间格式不对（要 HH:MM）")
        if bool(start) != bool(end):
            raise ValueError("起止时间要同时填写或同时留空")
        if start and start == end:
            start = end = ""
        task["minutes"] = mins
        task["start"] = start
        task["end"] = end
        task["message"] = _clean_message(obj.get("message"), "该休息一下啦，用户。")
        task["next_at"] = round(now + mins * 60.0, 3)
    elif kind == "annual":
        month = _int_in(obj.get("month"), 1, 12)
        if not month:
            raise ValueError("月份不对（1 ~ 12）")
        lunar = bool(obj.get("lunar"))
        if lunar and _LunarDate is None:
            raise ValueError("缺少农历换算组件 lunardate")
        maxd = 30 if lunar else calendar.monthrange(2024, month)[1]
        day = _int_in(obj.get("day"), 1, maxd)
        if not day:
            raise ValueError("日期不对（%d月只有 1 ~ %d 日）" % (month, maxd))
        hhmm = _hhmm(obj.get("time") or "09:00")
        if not hhmm:
            raise ValueError("时间格式不对（要 HH:MM，例如 09:00）")
        occasion = str(obj.get("occasion") or "custom").strip().lower()
        if occasion not in ("birthday", "anniversary", "custom"):
            occasion = "custom"
        task["month"] = month
        task["day"] = day
        task["lunar"] = lunar
        task["time"] = hhmm
        task["occasion"] = occasion
        default_title = {"birthday": "生日提醒", "anniversary": "纪念日提醒"}.get(occasion, "每年提醒")
        task["title"] = _clean_title(title_in, default_title)
        default_msg = {"birthday": "今天是用户的生日。",
                       "anniversary": "今天是我们的纪念日。",
                       "custom": "每年这一天提醒你。"}[occasion]
        task["message"] = _clean_message(obj.get("message"), default_msg)
        if occasion in ("birthday", "anniversary"):
            task["pool"] = occasion
        task["last_year"] = 0
        d_this = _annual_date(task, time.localtime(now).tm_year)
        if d_this is not None and _date_ts(d_this, hhmm) < now:
            task["last_year"] = time.localtime(now).tm_year
        task["last_fire"] = 0
    else:  # pomodoro
        mins = _int_in(obj.get("minutes", 25), 1, 180)
        rest = _int_in(obj.get("rest", 5), 1, 60)
        if not mins:
            raise ValueError("专注分钟数不对（1 ~ 180）")
        if not rest:
            raise ValueError("休息分钟数不对（1 ~ 60）")
        task["minutes"] = mins
        task["rest"] = rest
        task["phase"] = "work"
        task["message"] = ""
        task["next_at"] = round(now + mins * 60.0, 3)
    return task


def add_task(obj, now=None):
    """Validate and persist a new task; returns the stored task dict."""
    now = time.time() if now is None else float(now)
    task = _build_task(obj, now)
    with _lock:
        tasks, _ = _load_locked()
        task["id"] = _new_id(tasks)
        tasks.append(task)
        _save_locked(tasks)
    return _public(task)


def put_task(tid, obj, now=None):
    """Create or replace an auto-synced task under a fixed id (keeps user toggle)."""
    now = time.time() if now is None else float(now)
    task = _build_task(obj, now)
    tid = str(tid)
    if obj.get("source_memory_id") is not None:
        task["source_memory_id"] = obj.get("source_memory_id")
    if obj.get("source_sig"):
        task["source_sig"] = obj.get("source_sig")
    with _lock:
        tasks, _ = _load_locked()
        old = next((x for x in tasks if x.get("id") == tid), None)
        if old is not None:
            task["id"] = tid
            if "enabled" not in obj:
                task["enabled"] = bool(old.get("enabled", True))
            if old.get("kind") == task.get("kind"):
                task["last_fire"] = old.get("last_fire", 0)
                same_when = all(old.get(k) == task.get(k) for k in ("month", "day", "lunar", "time"))
                if same_when:
                    task["last_year"] = old.get("last_year", 0)
            tasks[tasks.index(old)] = task
        else:
            task["id"] = tid
            tasks.append(task)
        _save_locked(tasks)
    return _public(task)


def delete_synced(keep_ids):
    """Remove auto-synced tasks whose memory id is no longer in keep_ids."""
    keep = {str(x) for x in keep_ids}
    with _lock:
        tasks, _ = _load_locked()
        out = []
        removed = 0
        for t in tasks:
            sid = t.get("source_memory_id")
            if sid is not None and str(sid) not in keep:
                removed += 1
                continue
            out.append(t)
        if removed:
            _save_locked(out)
    return removed


def list_tasks():
    with _lock:
        tasks, changed = _load_locked()
        if changed:
            _save_locked(tasks)
        return [_public(t) for t in tasks]


def get_task(tid):
    for t in list_tasks():
        if t.get("id") == tid:
            return t
    return None


def update_task(tid, patch, now=None):
    """Patch allowed fields of an existing task; returns the updated task or None."""
    if not isinstance(patch, dict):
        raise ValueError("格式不对，需要 JSON")
    now = time.time() if now is None else float(now)
    with _lock:
        tasks, _ = _load_locked()
        t = next((x for x in tasks if x.get("id") == tid), None)
        if t is None:
            return None
        kind = t.get("kind")
        if "enabled" in patch:
            en = bool(patch.get("enabled"))
            if en and not t.get("enabled"):
                if kind == "interval":
                    t["next_at"] = round(now + _clamp_int(t.get("minutes", 60), 1, 1440, 60) * 60.0, 3)
                elif kind == "pomodoro":
                    t["phase"] = "work"
                    t["next_at"] = round(now + _clamp_int(t.get("minutes", 25), 1, 180, 25) * 60.0, 3)
                elif kind == "daily":
                    t["dismiss_date"] = ""
                    if t.get("last_date") == _today(now) and now - float(t.get("last_fire") or 0) > 1800:
                        t["last_date"] = ""
                        t["last_fire"] = 0
                elif kind == "once" and t.get("fired"):
                    raise ValueError("这条提醒已经响过了，重新设置时间吧")
            t["enabled"] = en
        if "title" in patch:
            t["title"] = _clean_title(patch.get("title"), t.get("title") or "提醒")
        if "screen" in patch:
            t["screen"] = _clean_screen(patch.get("screen"))
        if "message" in patch and kind in ("once", "daily", "interval", "annual"):
            t["message"] = _clean_message(patch.get("message"), t.get("message") or DEFAULT_ONCE_LINE)
        if kind == "daily":
            if "time" in patch:
                hhmm = _hhmm(patch.get("time"))
                if not hhmm:
                    raise ValueError("时间格式不对（要 HH:MM，例如 21:30）")
                t["time"] = hhmm
                t["dismiss_date"] = ""
                t["last_date"] = ""
                t["last_fire"] = 0
                target = _ts_today(now, hhmm)
                if target is not None and now >= target:
                    t["last_date"] = _today(now)
                    t["last_fire"] = round(now, 3)
            if "repeat_min" in patch:
                rep = _int_in(patch.get("repeat_min"), 0, 180)
                if rep is None:
                    raise ValueError("重复间隔不对（0 ~ 180 分钟）")
                t["repeat_min"] = rep
        elif kind == "interval":
            mins = t.get("minutes", 60)
            start, end = t.get("start", ""), t.get("end", "")
            if "minutes" in patch:
                mins = _int_in(patch.get("minutes"), 1, 1440)
                if not mins:
                    raise ValueError("间隔分钟数不对（1 ~ 1440）")
                t["minutes"] = mins
                t["next_at"] = round(now + mins * 60.0, 3)
            if "start" in patch or "end" in patch:
                ns = patch.get("start", start)
                ne = patch.get("end", end)
                ns = _hhmm(ns, strict=False) if str(ns or "").strip() else ""
                ne = _hhmm(ne, strict=False) if str(ne or "").strip() else ""
                if ns is None or ne is None:
                    raise ValueError("活跃时间格式不对（要 HH:MM）")
                if bool(ns) != bool(ne):
                    raise ValueError("起止时间要同时填写或同时留空")
                if ns and ns == ne:
                    ns = ne = ""
                t["start"], t["end"] = ns, ne
                t["next_at"] = round(now + _clamp_int(t.get("minutes", 60), 1, 1440, 60) * 60.0, 3)
        elif kind == "pomodoro":
            mins = t.get("minutes", 25)
            rest = t.get("rest", 5)
            reset = False
            if "minutes" in patch:
                mins = _int_in(patch.get("minutes"), 1, 180)
                if not mins:
                    raise ValueError("专注分钟数不对（1 ~ 180）")
                reset = True
            if "rest" in patch:
                rest = _int_in(patch.get("rest"), 1, 60)
                if not rest:
                    raise ValueError("休息分钟数不对（1 ~ 60）")
                reset = True
            t["minutes"], t["rest"] = mins, rest
            if reset:
                t["phase"] = "work"
                t["next_at"] = round(now + mins * 60.0, 3)
        elif kind == "once":
            if "at" in patch or "in_minutes" in patch or "in_seconds" in patch:
                at = patch.get("at")
                try:
                    at = float(at) if at is not None and str(at).strip() != "" else None
                except (TypeError, ValueError):
                    at = None
                if at is None:
                    try:
                        if "in_minutes" in patch and str(patch.get("in_minutes")).strip() != "":
                            at = now + float(patch.get("in_minutes")) * 60.0
                        elif "in_seconds" in patch and str(patch.get("in_seconds")).strip() != "":
                            at = now + float(patch.get("in_seconds"))
                    except (TypeError, ValueError):
                        at = None
                if at is None or at < now + 1 or at > now + MAX_ONCE_AHEAD:
                    raise ValueError("倒计时时间不对（1 秒 ~ 730 天）")
                t["at"] = round(at, 3)
                t["fired"] = False
        elif kind == "annual":
            changed_when = False
            if any(k in patch for k in ("month", "day", "lunar")):
                month = _int_in(patch.get("month", t.get("month")), 1, 12)
                if not month:
                    raise ValueError("月份不对（1 ~ 12）")
                lunar = bool(patch.get("lunar", t.get("lunar")))
                maxd = 30 if lunar else calendar.monthrange(2024, month)[1]
                day = _int_in(patch.get("day", t.get("day")), 1, maxd)
                if not day:
                    raise ValueError("日期不对（%d月只有 1 ~ %d 日）" % (month, maxd))
                t["month"], t["day"], t["lunar"] = month, day, lunar
                changed_when = True
            if "time" in patch:
                hhmm = _hhmm(patch.get("time") or "09:00")
                if not hhmm:
                    raise ValueError("时间格式不对（要 HH:MM，例如 09:00）")
                t["time"] = hhmm
                changed_when = True
            if "occasion" in patch:
                occ = str(patch.get("occasion") or "custom").strip().lower()
                if occ in ("birthday", "anniversary", "custom"):
                    old_occ = t.get("occasion") or "custom"
                    t["occasion"] = occ
                    if occ in ("birthday", "anniversary"):
                        t["pool"] = occ
                    elif "pool" in t:
                        t.pop("pool", None)
                    if occ != old_occ:
                        def_titles = {"birthday": "生日提醒", "anniversary": "纪念日提醒", "custom": "每年提醒"}
                        def_msgs = {"birthday": "今天是用户的生日。",
                                    "anniversary": "今天是我们的纪念日。",
                                    "custom": "每年这一天提醒你。"}
                        def_screens = {"birthday": "birthday", "anniversary": "anniversary",
                                       "custom": "schedule"}
                        if not t.get("title") or t.get("title") == def_titles[old_occ]:
                            t["title"] = def_titles[occ]
                        if not t.get("message") or t.get("message") == def_msgs[old_occ]:
                            t["message"] = def_msgs[occ]
                        if t.get("screen") in ("", "schedule", "birthday", "anniversary"):
                            t["screen"] = def_screens[occ]
            if changed_when:
                t["last_year"] = 0
                d_this = _annual_date(t, time.localtime(now).tm_year)
                if d_this is not None and _date_ts(d_this, t.get("time") or "09:00") < now:
                    t["last_year"] = time.localtime(now).tm_year
        _save_locked(tasks)
        return _public(t)


def delete_task(tid):
    with _lock:
        tasks, _ = _load_locked()
        hit = next((x for x in tasks if x.get("id") == tid), None)
        if hit is None:
            return False
        if hit.get("id") in BUILTIN_IDS:
            raise ValueError("内置关怀提醒不能删除，只能关闭")
        tasks = [x for x in tasks if x.get("id") != tid]
        _save_locked(tasks)
        return True


def dismiss(tid, now=None):
    """Web '解除': daily -> silence until tomorrow; interval/pomodoro -> snooze one round."""
    now = time.time() if now is None else float(now)
    with _lock:
        tasks, _ = _load_locked()
        t = next((x for x in tasks if x.get("id") == tid), None)
        if t is None:
            return None
        kind = t.get("kind")
        if kind == "daily":
            t["dismiss_date"] = _today(now)
            t["last_fire"] = round(now, 3)
        elif kind == "once":
            t["fired"] = True
            t["enabled"] = False
        elif kind == "annual":
            t["last_year"] = time.localtime(now).tm_year
        elif kind == "interval":
            mins = _clamp_int(t.get("minutes", 60), 1, 1440, 60)
            t["next_at"] = round(now + mins * 60.0, 3)
        elif kind == "pomodoro":
            if t.get("phase") == "rest":
                t["next_at"] = round(now + _clamp_int(t.get("rest", 5), 1, 60, 5) * 60.0, 3)
            else:
                t["next_at"] = round(now + _clamp_int(t.get("minutes", 25), 1, 180, 25) * 60.0, 3)
        t["last_fire"] = round(now, 3)
        _save_locked(tasks)
        return _public(t)


def delete_custom():
    """Remove all custom (non-builtin, non-memory-synced) tasks."""
    with _lock:
        tasks, _ = _load_locked()
        keep = [t for t in tasks if t.get("id") in BUILTIN_IDS or t.get("source_memory_id") is not None]
        n = len(tasks) - len(keep)
        if n:
            _save_locked(keep)
        return n


# ---------------------------------------------------------------- scheduler
def pick_due(now=None, can_deliver=True):
    """Return tasks that should fire at `now` (only consumed when can_deliver)."""
    now = time.time() if now is None else float(now)
    today = _today(now)
    hhmm = _hhmm_now(now)
    due = []
    with _lock:
        tasks, changed = _load_locked()
        for t in tasks:
            if not t.get("enabled"):
                continue
            kind = t.get("kind")
            if kind == "once":
                try:
                    at = float(t.get("at") or 0)
                except (TypeError, ValueError):
                    at = 0
                if t.get("fired") or at <= 0 or now < at:
                    continue
                if not can_deliver:
                    if now - at > ONCE_EXPIRE:
                        t["fired"] = True
                        t["enabled"] = False
                        changed = True
                    continue
                t["fired"] = True
                t["enabled"] = False
                t["last_fire"] = round(now, 3)
                changed = True
                due.append(_public(t))
            elif kind == "daily":
                target = _ts_today(now, t.get("time") or "21:30")
                if target is None or now < target or now - target > DAILY_WINDOW:
                    continue
                if t.get("dismiss_date") == today:
                    continue
                last = float(t.get("last_fire") or 0)
                rep = _clamp_int(t.get("repeat_min", 0), 0, 180, 0)
                if t.get("last_date") == today:
                    if rep <= 0 or now - last < rep * 60:
                        continue
                if not can_deliver:
                    continue
                t["last_date"] = today
                t["last_fire"] = round(now, 3)
                changed = True
                due.append(_public(t))
            elif kind == "interval":
                mins = _clamp_int(t.get("minutes", 60), 1, 1440, 60)
                start, end = t.get("start") or "", t.get("end") or ""
                next_at = float(t.get("next_at") or 0)
                if not _in_window(hhmm, start, end):
                    ws = _next_window_start(now, start, end)
                    if ws is not None:
                        target = ws + mins * 60.0
                        if abs(next_at - target) > 1:
                            t["next_at"] = round(target, 3)
                            changed = True
                    continue
                if next_at <= 0:
                    t["next_at"] = round(now + mins * 60.0, 3)
                    changed = True
                    continue
                if now < next_at:
                    continue
                if not can_deliver:
                    continue
                t["next_at"] = round(now + mins * 60.0, 3)
                t["last_fire"] = round(now, 3)
                changed = True
                due.append(_public(t))
            elif kind == "pomodoro":
                mins = _clamp_int(t.get("minutes", 25), 1, 180, 25)
                rest = _clamp_int(t.get("rest", 5), 1, 60, 5)
                next_at = float(t.get("next_at") or 0)
                if next_at <= 0:
                    t["next_at"] = round(now + mins * 60.0, 3)
                    changed = True
                    continue
                if now < next_at:
                    continue
                if not can_deliver:
                    continue
                phase = t.get("phase") or "work"
                ev = _public(t)
                if phase == "work":
                    t["phase"] = "rest"
                    t["next_at"] = round(now + rest * 60.0, 3)
                    ev["phase_fired"] = "focus"
                else:
                    t["phase"] = "work"
                    t["next_at"] = round(now + mins * 60.0, 3)
                    ev["phase_fired"] = "break"
                t["last_fire"] = round(now, 3)
                changed = True
                due.append(ev)
            elif kind == "annual":
                year = time.localtime(now).tm_year
                if _int_in(t.get("last_year", 0), 0, 9999) == year:
                    continue
                d = _annual_date(t, year)
                if d is None:
                    continue
                target = _date_ts(d, t.get("time") or "09:00")
                if now < target:
                    continue
                if now - target > ANNUAL_WINDOW:
                    t["last_year"] = year
                    changed = True
                    continue
                if not can_deliver:
                    continue
                t["last_year"] = year
                t["last_fire"] = round(now, 3)
                changed = True
                due.append(_public(t))
        if changed:
            _save_locked(tasks)
    return due


def pick_line(task):
    pf = task.get("phase_fired")
    if pf == "focus":
        pool = "focus_done"
    elif pf == "break":
        pool = "break_done"
    else:
        pool = task.get("pool") or ""
    if pool and POOLS.get(pool):
        return random.choice(POOLS[pool])
    msg = _clean_text(task.get("message"), 120)
    return msg or DEFAULT_ONCE_LINE


def pick_screen(task):
    pf = task.get("phase_fired")
    if pf == "focus":
        return "tea"
    if pf == "break":
        return ""
    s = str(task.get("screen") or "")
    return s if s in SCREENS else ""


def all_lines():
    lines = []
    for pool in POOLS.values():
        lines.extend(pool)
    for t in list_tasks():
        if t.get("kind") in ("once", "daily", "interval", "annual"):
            msg = _clean_text(t.get("message"), 120)
            if msg:
                lines.append(msg)
    return lines


def brief():
    tasks = list_tasks()
    enabled = [t for t in tasks if t.get("enabled")]
    return {"total": len(tasks), "enabled": len(enabled)}


# ---------------------------------------------------------------- voice parsing
_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNITS = {"十": 10, "百": 100, "千": 1000}
_FW = str.maketrans("０１２３４５６７８９．：", "0123456789.:")
_DUR_UNITS = {"秒": 1, "秒钟": 1, "分": 60, "分钟": 60, "刻钟": 900,
              "小时": 3600, "个小时": 3600, "钟头": 3600, "个钟头": 3600, "个钟": 3600}
_DUR_RE = re.compile(
    r"(?:过|再过|等|等个)?\s*([0-9]+(?:\.[0-9]+)?|[零一二两三四五六七八九十百千半]+)\s*"
    r"(秒钟|秒|分钟|分|个小时|个钟头|小时|钟头|刻钟|个钟)\s*(?:之?后|以后|后)")
_CUE_WORDS = ("提醒", "叫我", "闹钟", "计时", "倒计时", "通知我")
_CANCEL_RE = re.compile(
    r"^(?:帮我)?(?:取消|清空|删掉|删除|关掉)(?:所有|全部)?(?:的)?(?:定时)?提醒(?:吧|了|啦)?$")
_LIST_SET = {"我的提醒", "提醒列表", "查看提醒", "看看提醒", "有哪些提醒", "有什么提醒",
             "现在有哪些提醒", "现在有什么提醒", "查一下提醒", "查查提醒", "还有哪些提醒",
             "我有哪些提醒", "提醒有哪些", "几个提醒", "有哪些定时提醒"}


def _cn_int(s):
    total = 0
    section = 0
    number = 0
    for ch in s:
        if ch in _CN_DIGITS:
            number = _CN_DIGITS[ch]
        elif ch in _CN_UNITS:
            u = _CN_UNITS[ch]
            if number == 0:
                number = 1
            section += number * u
            number = 0
        else:
            return 0
    return total + section + number


def _dur_seconds(num, unit):
    if num == "半":
        val = 0.5
    elif re.match(r"^\d", num):
        try:
            val = float(num)
        except ValueError:
            return 0
    else:
        val = float(_cn_int(num))
    sec = int(round(val * _DUR_UNITS.get(unit, 0)))
    return sec


def _clean_reminder_msg(s):
    s = re.sub(r"[\s，。！？!?、,.：:；;]+", " ", str(s or "")).strip()
    prev = None
    while prev != s:
        prev = s
        s = re.sub(r"^(?:帮我|麻烦|请|设个|设一个|设置一个|设置|定个|定一个|定|加个|加一个|添加|新增|"
                   r"提醒一下我|提醒一下|提醒我|提醒|叫我|通知我|告诉我|记得|一下|一声|我|要|该|去|别忘了)\s*",
                   "", s).strip()
    s = re.sub(r"\s+", " ", s).strip(" ，。！？!?、,.：:；;")
    return s[:40]


_PERIOD = "凌晨|清晨|早上|早晨|上午|中午|下午|傍晚|晚上|夜里|今晚|明晚|今早|明早"
_CLOCK_COLON_RE = re.compile(r"(%s)?\s*([01]?\d|2[0-3])\s*:\s*([0-5]\d)" % _PERIOD)
_CLOCK_DIAN_RE = re.compile(
    r"(%s)?\s*(\d{1,2}|[零〇一二两三四五六七八九十]{1,3})\s*(?:点钟|点|时)\s*"
    r"(?:(半)|(\d{1,2})\s*分?|([零〇一二两三四五六七八九十]{1,3})\s*分)?" % _PERIOD)
_CN_MONTH = r"(?:\d{1,2}|十[一二]?|[一二三四五六七八九正冬腊])"
_CN_DAY = r"(?:(?:初|廿|卅)?(?:[0-9]{1,2}|[零〇一二两三四五六七八九十]{1,3}))"
_LUNAR_MD_RE = re.compile(r"(?:农历|阴历)\s*(%s)\s*月\s*(%s)\s*(?:号|日)?" % (_CN_MONTH, _CN_DAY))
_LUNAR_SHORT_RE = re.compile(r"(?:农历|阴历)\s*(%s)\s*月初\s*(%s)" % (_CN_MONTH, _CN_DAY))
_LUNAR_MD2_RE = re.compile(r"(%s)\s*月初\s*(%s)" % (_CN_MONTH, _CN_DAY))
_GREG_MD_RE = re.compile(r"(?:(\d{4})\s*年\s*)?(%s)\s*月\s*(%s)\s*(?:号|日)" % (_CN_MONTH, _CN_DAY))


def _num(s):
    s = str(s or "").strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    digits = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9}
    if s in digits:
        return digits[s]
    if s == "十":
        return 10
    if s.startswith("十") and len(s) == 2:
        return 10 + digits.get(s[1], 0)
    if "十" in s:
        a, b = s.split("十", 1)
        tens = digits.get(a, 1) if a else 1
        ones = digits.get(b, 0) if b else 0
        return tens * 10 + ones
    if all(ch in digits for ch in s):
        return int("".join(str(digits[ch]) for ch in s))
    return None


def _month_num(s):
    s = str(s or "").strip()
    return {"正": 1, "冬": 11, "腊": 12}.get(s) or _num(s)


def _day_num(s):
    s = str(s or "").strip()
    if s.startswith("初"):
        return _num(s[1:]) if len(s) > 1 else 1
    if s.startswith("廿"):
        return 20 + (_num(s[1:]) if len(s) > 1 else 0)
    if s.startswith("卅"):
        return 30 + (_num(s[1:]) if len(s) > 1 else 0)
    return _num(s)


def _apply_period(h, period):
    if period in ("下午", "傍晚", "晚上", "夜里", "今晚", "明晚") and 1 <= h < 12:
        return h + 12
    if period in ("凌晨", "晚上", "夜里", "今晚", "明晚") and h == 12:
        return 0
    return h


def _find_clock(raw):
    best = None
    for m in _CLOCK_COLON_RE.finditer(raw):
        h, mi = int(m.group(2)), int(m.group(3))
        cand = {"hh": h, "mm": mi, "span": m.span(), "period": m.group(1) or ""}
        if best is None or cand["span"][0] < best["span"][0]:
            best = cand
    for m in _CLOCK_DIAN_RE.finditer(raw):
        h = _num(m.group(2))
        if h is None:
            continue
        if m.group(3):
            mi = 30
        elif m.group(4):
            mi = int(m.group(4))
        elif m.group(5):
            mi = _num(m.group(5)) or 0
        else:
            mi = 0
        if not (0 <= h <= 23 and 0 <= mi <= 59):
            continue
        period = m.group(1) or ""
        h2 = _apply_period(h, period)
        cand = {"hh": h2, "mm": mi, "span": m.span(), "period": period}
        if best is None or cand["span"][0] < best["span"][0]:
            best = cand
    if best:
        best["text"] = "%02d:%02d" % (best["hh"], best["mm"])
    return best


def _parse_date_expr(raw):
    for rx, lunar in ((_LUNAR_MD_RE, True), (_LUNAR_SHORT_RE, True),
                      (_LUNAR_MD2_RE, True), (_GREG_MD_RE, False)):
        m = rx.search(raw)
        if not m:
            continue
        if lunar:
            month = _month_num(m.group(1))
            day = _day_num(m.group(2))
            year = None
        else:
            year = int(m.group(1)) if m.group(1) else None
            month = _month_num(m.group(2))
            day = _day_num(m.group(3))
        if not month or not day or not (1 <= month <= 12):
            continue
        maxd = 30 if lunar else calendar.monthrange(2024, month)[1]
        if not (1 <= day <= maxd):
            continue
        return {"lunar": lunar, "month": month, "day": day, "year": year,
                "has_year": year is not None, "span": m.span()}
    return None


def _strip_spans(raw, spans):
    out = []
    last = 0
    for s, e in sorted(spans):
        if s < last:
            continue
        out.append(raw[last:s])
        out.append(" ")
        last = e
    out.append(raw[last:])
    return "".join(out)


def _clean_after(raw, spans):
    s = _strip_spans(raw, spans)
    s = re.sub(r"每天|每日|每晚|每年|农历|阴历|公历|阳历|明年|后年|今年|大后天|后天|明天|明日|"
               r"今天|今晚|明晚|今早|明早|下周|下星期|下礼拜|这周|本周|这星期|"
               r"凌晨|清晨|早上|早晨|上午|中午|下午|傍晚|晚上|夜里", " ", s)
    s = re.sub(r"(?:星期|周|礼拜)[一二三四五六日天1-7]", " ", s)
    s = _clean_reminder_msg(s)
    s = re.sub(r"(?:提醒一下我|提醒我|叫我|通知我|提醒)$", "", s).strip()
    return s[:40]


def _default_msg_for(raw_text, fallback):
    if any(k in raw_text for k in ("喝水", "喝点水", "喝口水", "水杯", "温水")):
        return "该喝口水啦，用户。"
    if any(k in raw_text for k in ("吃药", "服药", "用药")):
        return "到点吃药啦，用户。"
    return fallback


def _parse_interval(raw, compact):
    if "每" not in compact or any(k in compact for k in ("每天", "每日", "每晚")):
        return None
    minutes = None
    span = None
    m = re.search(r"每(?:隔)?\s*(半)\s*个?\s*(?:分钟|分|小时|钟头)", raw)
    if m:
        minutes, span = 30, m.span()
    if minutes is None:
        m = re.search(r"每(?:隔)?\s*(\d+|[零〇一二两三四五六七八九十]+)\s*个?\s*(分钟|分|小时|钟头)", raw)
        if m:
            n = _num(m.group(1))
            if n:
                minutes = n if m.group(2) in ("分钟", "分") else n * 60
                span = m.span()
    if minutes is None:
        m = re.search(r"每(?:个)?\s*(小时|钟头)", raw)
        if m:
            minutes, span = 60, m.span()
    if not minutes or not span or not (1 <= minutes <= 1440):
        return None
    msg = _clean_after(raw, [span])
    if not msg:
        msg = _default_msg_for(raw, "该休息一下啦，用户。")
    return {"mode": "interval", "minutes": minutes, "message": msg,
            "screen": _auto_screen(msg, "schedule")}


def _parse_daily(raw, compact):
    if not any(k in compact for k in ("每天", "每日", "每晚")):
        return None
    clock = _find_clock(raw)
    if not clock:
        return None
    hh, mm = clock["hh"], clock["mm"]
    if "每晚" in compact and not clock.get("period") and 1 <= hh < 12:
        hh += 12
    msg = _clean_after(raw, [clock["span"]])
    if not msg:
        msg = _default_msg_for(raw, "到点啦，用户。")
    return {"mode": "daily", "time": "%02d:%02d" % (hh, mm), "message": msg,
            "screen": _auto_screen(msg, "schedule")}


def _parse_relative_day(raw, compact, now):
    lt = time.localtime(now)
    today = _dt.date(lt.tm_year, lt.tm_mon, lt.tm_mday)
    today_wd = lt.tm_wday
    delta = None
    spans = []
    m = None
    for word, d in (("大后天", 3), ("后天", 2), ("明天", 1), ("明日", 1), ("明早", 1), ("明晚", 1),
                    ("今天", 0), ("今晚", 0), ("今早", 0)):
        idx = raw.find(word)
        if idx >= 0:
            delta = d
            spans.append((idx, idx + len(word)))
            break
    if delta is None:
        m = re.search(r"(下周|下星期|下礼拜|这周|本周|这星期|周|星期|礼拜)([一二三四五六日天1-7])", raw)
        if not m:
            return None
        wd_map = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6,
                  "1": 0, "2": 1, "3": 2, "4": 3, "5": 4, "6": 5, "7": 6}
        prefix, wd = m.group(1), wd_map[m.group(2)]
        if prefix in ("下周", "下星期", "下礼拜"):
            delta = (7 - today_wd) + wd
        else:
            delta = (wd - today_wd) % 7
        spans.append(m.span())
    clock = _find_clock(raw)
    if not clock:
        return None
    spans.append(clock["span"])
    target = today + _dt.timedelta(days=delta)
    ts = _date_ts(target, clock["text"])
    if ts <= now:
        this_week = bool(m and m.group(1) in ("这周", "本周", "这星期"))
        next_week = bool(m and m.group(1) in ("下周", "下星期", "下礼拜"))
        if m and not this_week and not next_week and delta == 0:
            ts = _date_ts(target + _dt.timedelta(days=7), clock["text"])
        else:
            return None
    if ts > now + MAX_ONCE_AHEAD:
        return None
    msg = _clean_after(raw, spans)
    return {"mode": "once", "at": round(ts, 3), "message": msg,
            "screen": _auto_screen(msg, "schedule")}


def parse_voice(text):
    """Parse spoken reminder commands. Returns a dict or None (fall through to LLM)."""
    raw = str(text or "").translate(_FW).strip()
    compact = re.sub(r"[\s，。！？!?、,.：:；;]+", "", raw)
    if not compact:
        return None
    if "番茄钟" in compact or "番茄计时" in compact:
        if any(k in compact for k in ("结束", "关掉", "关闭", "停止", "取消", "不要", "停掉", "停了")):
            return {"mode": "pomodoro_stop"}
        if any(k in compact for k in ("开始", "来一个", "来个", "启动", "开一个", "开个")):
            mins = 0
            m = _DUR_RE.search(raw.translate(_FW))
            if m:
                secs = _dur_seconds(m.group(1), m.group(2))
                if secs >= 60:
                    mins = max(1, min(180, secs // 60))
            return {"mode": "pomodoro_start", "minutes": mins or 25}
        return None
    if _CANCEL_RE.match(compact):
        return {"mode": "cancel"}
    if compact in _LIST_SET or re.match(
            r"^(?:我|现在|那|看看|查一下|查查)?(?:现在|目前)?(?:的)?(?:还有)?"
            r"(?:有哪些|有什么|几个|多少)?(?:定时)?提醒(?:有哪些|有什么|列表)?$", compact):
        return {"mode": "list"}
    if not any(k in compact for k in _CUE_WORDS):
        return None
    m = _DUR_RE.search(raw)
    if m:
        secs = _dur_seconds(m.group(1), m.group(2))
        if 1 <= secs <= MAX_ONCE_AHEAD:
            msg = _clean_reminder_msg(raw[m.end():])
            if not msg:
                before = raw[:m.start()]
                if any(k in before for k in ("提醒", "叫我")):
                    before = re.sub(r"从?现在起|从现在开始", "", before)
                    msg = _clean_reminder_msg(before)
            return {"mode": "once", "seconds": secs, "message": msg}
    iv = _parse_interval(raw, compact)
    if iv:
        return iv
    dl = _parse_daily(raw, compact)
    if dl:
        return dl
    now = time.time()
    de = _parse_date_expr(raw)
    if de:
        clock = _find_clock(raw)
        spans = [de["span"]] + ([clock["span"]] if clock else [])
        msg = _clean_after(raw, spans)
        occasion = ("birthday" if "生日" in compact else
                    "anniversary" if any(k in compact for k in ("纪念日", "周年")) else "custom")
        rel_year_word = any(k in compact for k in ("明年", "后年", "今年"))
        annual = not de["has_year"] and not rel_year_word
        if annual:
            hhmm = clock["text"] if clock else "09:00"
            if not msg:
                msg = {"birthday": "过生日", "anniversary": "纪念日"}.get(occasion, "")
            title = {"birthday": "生日提醒", "anniversary": "纪念日提醒"}.get(
                occasion, msg[:10] or "每年提醒")
            return {"mode": "annual", "month": de["month"], "day": de["day"],
                    "lunar": de["lunar"], "time": hhmm, "occasion": occasion,
                    "message": msg, "title": title}
        lt = time.localtime(now)
        if de["has_year"]:
            year = de["year"]
        elif "明年" in compact:
            year = lt.tm_year + 1
        elif "后年" in compact:
            year = lt.tm_year + 2
        else:
            year = lt.tm_year
        if de["lunar"]:
            d = _annual_date({"lunar": True, "month": de["month"], "day": de["day"]}, year)
        else:
            maxd = calendar.monthrange(year, de["month"])[1]
            d = _dt.date(year, de["month"], min(de["day"], maxd))
        if d is None:
            return None
        hhmm = clock["text"] if clock else "09:00"
        ts = _date_ts(d, hhmm)
        if ts <= now or ts > now + MAX_ONCE_AHEAD:
            return None
        return {"mode": "once", "at": round(ts, 3), "message": msg,
                "screen": _auto_screen(msg, "schedule")}
    rd = _parse_relative_day(raw, compact, now)
    if rd:
        return rd
    return None


def fmt_span(seconds):
    try:
        s = int(round(float(seconds)))
    except (TypeError, ValueError):
        return ""
    if s >= 3600 and s % 3600 == 0:
        return "%d小时" % (s // 3600)
    if s >= 3600:
        h, m = divmod(s, 3600)
        return "%d小时%d分钟" % (h, m // 60) if m >= 60 else "%d小时%d秒" % (h, m)
    if s >= 60 and s % 60 == 0:
        return "%d分钟" % (s // 60)
    if s >= 60:
        return "%d分%d秒" % (s // 60, s % 60)
    return "%d秒" % s


# ---------------------------------------------------------------- test CLI
if __name__ == "__main__":
    for s in ("十分钟后提醒我喝水", "25分钟后提醒我开会", "半小时之后提醒我收衣服",
              "1小时后叫我关火", "提醒我10分钟后喝水", "来一个25分钟的番茄钟",
              "结束番茄钟", "取消所有提醒", "我的提醒有哪些", "明天天气怎么样", "你怎么不提醒我"):
        print(repr(s), "->", parse_voice(s))
