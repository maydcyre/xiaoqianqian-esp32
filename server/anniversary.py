# -*- coding: utf-8 -*-
"""Sync dated long-term memories (birthdays / anniversaries) into yearly reminders.

Memory stays the single source of truth: each date memory gets one auto task
`mem_<memory_id>` in reminders.json. Gregorian dates are the default; lunar
dates are only used when the memory text explicitly says 农历/阴历.
"""
import calendar
import re

import memory
import reminders

_FW = str.maketrans("０１２３４５６７８９", "0123456789")
_CN_MONTH = r"(?:\d{1,2}|十[一二]?|[一二三四五六七八九正冬腊])"
_CN_DAY = r"(?:(?:初|廿|卅)?(?:[0-9]{1,2}|[零〇一二两三四五六七八九十]{1,3}))"
_LUNAR_MD_RE = re.compile(r"(?:农历|阴历)\s*(%s)\s*月\s*(%s)" % (_CN_MONTH, _CN_DAY))
_LUNAR_SHORT_RE = re.compile(r"(?:农历|阴历)\s*(%s)\s*月初\s*(%s)" % (_CN_MONTH, _CN_DAY))
_LUNAR_MD2_RE = re.compile(r"(%s)\s*月初\s*(%s)" % (_CN_MONTH, _CN_DAY))
_MD_RE = re.compile(r"(%s)\s*月\s*(%s)\s*(?:号|日)?" % (_CN_MONTH, _CN_DAY))


def parse_memory_date(text):
    """Parse a date memory into an annual reminder spec, or None."""
    raw = str(text or "").translate(_FW).strip()
    if not raw:
        return None
    if "生日" in raw or "出生" in raw:
        occasion = "birthday"
    elif any(k in raw for k in ("纪念日", "周年", "结婚", "认识", "恋爱", "在一起")):
        occasion = "anniversary"
    elif "每年" in raw:
        occasion = "custom"
    else:
        return None
    month = day = None
    lunar = False
    for rx, is_lunar in ((_LUNAR_MD_RE, True), (_LUNAR_SHORT_RE, True),
                         (_LUNAR_MD2_RE, True), (_MD_RE, False)):
        m = rx.search(raw)
        if not m:
            continue
        month = reminders._month_num(m.group(1))
        day = reminders._day_num(m.group(2))
        lunar = is_lunar
        break
    if not month or not day or not (1 <= month <= 12):
        return None
    maxd = 30 if lunar else calendar.monthrange(2024, month)[1]
    if not (1 <= day <= maxd):
        return None
    if lunar and reminders._LunarDate is None:
        return None
    title = {"birthday": "生日提醒", "anniversary": "纪念日提醒"}.get(occasion, raw[:12])
    message = {"birthday": "今天是用户的生日。",
               "anniversary": "今天是我们的纪念日。"}.get(occasion, raw[:100])
    return {"occasion": occasion, "month": month, "day": day, "lunar": lunar,
            "time": "09:00", "title": title, "message": message,
            "source_sig": "%s|%d|%d|%s" % (occasion, month, day, lunar)}


def sync(now=None):
    """Create/update/remove mem_<id> annual tasks to match date memories."""
    date_items = [it for it in memory.list_items() if it.get("kind") == "date"]
    wanted = {}
    keep_mem_ids = set()
    for it in date_items:
        parsed = parse_memory_date(it.get("text"))
        if not parsed:
            continue
        tid = "mem_%d" % int(it["id"])
        obj = dict(parsed)
        obj["kind"] = "annual"
        obj["source_memory_id"] = it["id"]
        obj["source_sig"] = parsed["source_sig"]
        wanted[tid] = obj
        keep_mem_ids.add(str(it["id"]))
    existing = {t["id"]: t for t in reminders.list_tasks()}
    added = updated = 0
    for tid, obj in wanted.items():
        old = existing.get(tid)
        if old and old.get("source_sig") == obj["source_sig"] and old.get("title") == obj["title"]:
            continue
        reminders.put_task(tid, obj, now=now)
        if old is not None:
            updated += 1
        else:
            added += 1
    removed = reminders.delete_synced(keep_mem_ids)
    return {"added": added, "updated": updated, "removed": removed, "total": len(wanted)}


if __name__ == "__main__":
    print(sync())
