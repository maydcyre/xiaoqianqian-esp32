# -*- coding: utf-8 -*-
"""Unit tests for D3 proactive reminders: annual/lunar, sync, voice date parsing."""
import calendar
import datetime as dt
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))

import memory
import reminders
import anniversary
import brain

FAIL = []
TMP = Path(tempfile.mkdtemp(prefix="proactive-"))
reminders.DATA = TMP / "reminders.json"
memory.DB = TMP / "memory.db"


def check(name, cond, extra=""):
    if cond:
        print("PASS", name)
    else:
        FAIL.append(name)
        print("FAIL", name, extra)


def ts_of(y, m, d, hh=0, mm=0):
    return time.mktime((y, m, d, hh, mm, 0, 0, 0, -1))


def test_parse_voice():
    p = reminders.parse_voice("每天八点提醒我吃药")
    check("daily med", p == {"mode": "daily", "time": "08:00", "message": "吃药", "screen": "med"}, p)
    p = reminders.parse_voice("每天晚上九点半提醒我喝水")
    check("daily night water", p and p["mode"] == "daily" and p["time"] == "21:30" and
          p["message"] == "喝水" and p["screen"] == "water", p)
    p = reminders.parse_voice("每日7:30提醒我喝水")
    check("daily colon", p and p["time"] == "07:30" and p["message"] == "喝水", p)
    p = reminders.parse_voice("每晚八点叫我吃药")
    check("daily 每晚", p and p["mode"] == "daily" and p["time"] == "20:00" and p["message"] == "吃药", p)

    p = reminders.parse_voice("每隔30分钟提醒我站起来活动")
    check("interval 30m", p and p["mode"] == "interval" and p["minutes"] == 30 and
          p["message"] == "站起来活动", p)
    p = reminders.parse_voice("每小时提醒我喝水")
    check("interval hourly", p and p["mode"] == "interval" and p["minutes"] == 60 and
          p["message"] == "喝水" and p["screen"] == "water", p)
    p = reminders.parse_voice("每半小时提醒我喝水")
    check("interval half hour", p and p["mode"] == "interval" and p["minutes"] == 30, p)
    p = reminders.parse_voice("每隔2小时提醒我活动一下")
    check("interval 2h", p and p["mode"] == "interval" and p["minutes"] == 120 and
          p["message"] == "活动一下", p)

    now = time.time()
    lt = time.localtime(now)
    td = dt.date(lt.tm_year, lt.tm_mon, lt.tm_mday) + dt.timedelta(days=1)
    p = reminders.parse_voice("明天早上九点提醒我开会")
    want = ts_of(td.year, td.month, td.day, 9, 0)
    check("once tomorrow 9", p and p["mode"] == "once" and abs(p["at"] - want) < 2 and
          p["message"] == "开会", p)
    p = reminders.parse_voice("后天下午三点提醒我交材料")
    td2 = td + dt.timedelta(days=1)
    want = ts_of(td2.year, td2.month, td2.day, 15, 0)
    check("once 后天 15", p and p["mode"] == "once" and abs(p["at"] - want) < 2 and
          p["message"] == "交材料", p)
    p = reminders.parse_voice("周五晚上八点提醒我看电影")
    today_wd = lt.tm_wday
    delta = (4 - today_wd) % 7
    wd_date = dt.date(lt.tm_year, lt.tm_mon, lt.tm_mday) + dt.timedelta(days=delta)
    want = ts_of(wd_date.year, wd_date.month, wd_date.day, 20, 0)
    if want <= now:
        wd_date += dt.timedelta(days=7)
        want = ts_of(wd_date.year, wd_date.month, wd_date.day, 20, 0)
    check("once Friday 20", p and p["mode"] == "once" and abs(p["at"] - want) < 2 and
          p["message"] == "看电影", p)
    p = reminders.parse_voice("下周一早上八点提醒我开会")
    delta = (7 - today_wd) + 0
    nd = dt.date(lt.tm_year, lt.tm_mon, lt.tm_mday) + dt.timedelta(days=delta)
    want = ts_of(nd.year, nd.month, nd.day, 8, 0)
    check("once next Monday 8", p and p["mode"] == "once" and abs(p["at"] - want) < 2, p)

    p = reminders.parse_voice("2月12号提醒我生日")
    check("annual greg default", p and p["mode"] == "annual" and p["month"] == 2 and
          p["day"] == 12 and p["lunar"] is False and p["occasion"] == "birthday" and
          p["time"] == "09:00", p)
    p = reminders.parse_voice("每年二月十二号提醒我过生日")
    check("annual 每年", p and p["mode"] == "annual" and p["month"] == 2 and p["day"] == 12 and
          p["lunar"] is False and p["occasion"] == "birthday", p)
    p = reminders.parse_voice("农历三月初三提醒我过生日")
    check("annual lunar", p and p["mode"] == "annual" and p["month"] == 3 and p["day"] == 3 and
          p["lunar"] is True and p["occasion"] == "birthday", p)
    p = reminders.parse_voice("每年5月20号下午三点提醒我纪念日")
    check("annual time", p and p["mode"] == "annual" and p["month"] == 5 and p["day"] == 20 and
          p["time"] == "15:00" and p["occasion"] == "anniversary", p)
    p = reminders.parse_voice("每年10月1号提醒我交物业费")
    check("annual custom", p and p["mode"] == "annual" and p["occasion"] == "custom" and
          p["message"] == "交物业费", p)
    p = reminders.parse_voice("明年2月12号提醒我交材料")
    p2 = reminders.parse_voice("2027年2月12号早上八点提醒我交材料")
    check("once explicit year", p and p["mode"] == "once" and p2 and p2["mode"] == "once" and
          time.localtime(p2["at"]).tm_year == 2027 and p2["message"] == "交材料", (p, p2))

    for text in ("明天天气怎么样", "你怎么不提醒我", "今天几号", "放首歌", "我在吃饭",
                 "提醒我一下明天要开会", "每天提醒我吃药"):
        got = reminders.parse_voice(text)
        check("no-steal %s" % text, got is None, got)


def test_annual_scheduler():
    base = ts_of(2026, 2, 12, 8, 0)
    t = reminders.add_task({"kind": "annual", "month": 2, "day": 12, "time": "09:00",
                            "occasion": "birthday", "title": "生日提醒"}, now=base)
    check("annual fields", t["kind"] == "annual" and t["screen"] == "birthday" and
          t.get("pool") == "birthday" and
          reminders.annual_next(t, now=base)["date"] == "2026-02-12", t)
    due = reminders.pick_due(now=base + 30 * 60, can_deliver=True)
    check("annual not before 9", all(d["id"] != t["id"] for d in due))
    due = reminders.pick_due(now=base + 3600, can_deliver=True)
    ev = next((d for d in due if d["id"] == t["id"]), None)
    check("annual fires at 9", ev is not None, due)
    check("annual line pool", ev and "生日" in reminders.pick_line(ev), ev and reminders.pick_line(ev))
    check("annual screen", ev and reminders.pick_screen(ev) == "birthday")
    check("annual last_year set", reminders.get_task(t["id"]).get("last_year") == 2026)
    due = reminders.pick_due(now=base + 2 * 3600, can_deliver=True)
    check("annual once per year", all(d["id"] != t["id"] for d in due))
    due = reminders.pick_due(now=ts_of(2027, 2, 12, 9, 5), can_deliver=True)
    check("annual fires next year", any(d["id"] == t["id"] for d in due))

    late = ts_of(2026, 2, 12, 12, 0)
    t2 = reminders.add_task({"kind": "annual", "month": 2, "day": 12, "time": "09:00"}, now=late)
    due = reminders.pick_due(now=late + 60, can_deliver=True)
    check("annual added after today's time skips this year", all(d["id"] != t2["id"] for d in due))

    t29 = reminders.add_task({"kind": "annual", "month": 2, "day": 29, "time": "09:00"}, now=base)
    nx = reminders.annual_next(t29, now=ts_of(2027, 1, 1))
    check("feb29 non leap -> feb28", nx and nx["date"] == "2027-02-28", nx)
    nx = reminders.annual_next(t29, now=ts_of(2027, 3, 1))
    check("feb29 leap year -> feb29", nx and nx["date"] == "2028-02-29", nx)

    from lunardate import LunarDate
    solar = LunarDate(2026, 3, 3).to_solar_date()
    tl = reminders.add_task({"kind": "annual", "month": 3, "day": 3, "lunar": True,
                             "time": "09:00", "occasion": "birthday"}, now=ts_of(2026, 1, 1))
    check("lunar solar conversion", reminders._annual_date(tl, 2026) == solar,
          (reminders._annual_date(tl, 2026), solar))
    due = reminders.pick_due(now=ts_of(solar.year, solar.month, solar.day, 9, 1), can_deliver=True)
    check("lunar annual fires", any(d["id"] == tl["id"] for d in due), solar)

    up = reminders.update_task(t29["id"], {"month": 3, "day": 8, "time": "10:30"},
                               now=ts_of(2026, 1, 1))
    check("annual update", up["month"] == 3 and up["day"] == 8 and up["time"] == "10:30", up)
    ta = reminders.add_task({"kind": "annual", "month": 7, "day": 7, "time": "09:00",
                             "occasion": "birthday"}, now=base)
    up = reminders.update_task(ta["id"], {"occasion": "custom"})
    check("annual occasion -> custom resets defaults",
          up["screen"] == "schedule" and up["title"] == "每年提醒" and
          up["message"] == "每年这一天提醒你。" and "pool" not in up, up)
    up = reminders.update_task(ta["id"], {"occasion": "anniversary"})
    check("annual occasion -> anniversary screen/pool",
          up["screen"] == "anniversary" and up.get("pool") == "anniversary", up)
    for bad, frag in (({"kind": "annual", "month": 13, "day": 1}, "月份"),
                      ({"kind": "annual", "month": 4, "day": 31}, "日期"),
                      ({"kind": "annual", "month": 2, "day": 30}, "日期"),
                      ({"kind": "annual", "month": 3, "day": 31, "lunar": True}, "日期")):
        try:
            reminders.add_task(bad, now=base)
            check("reject annual %s" % bad, False)
        except ValueError as e:
            check("reject annual %s" % bad, frag in str(e), str(e))
    check("all_lines has birthday pool", reminders.POOLS["birthday"][0] in reminders.all_lines())


def test_memory_sync():
    # clean baseline tasks except builtins for clarity
    reminders.delete_custom()
    memory.add("date", "我的生日是二月十二号", source="test")
    memory.add("date", "纪念日是5月20日", source="test")
    memory.add("date", "农历三月初三生日", source="test")
    memory.add("pref", "我喜欢喝冰美式", source="test")
    r1 = anniversary.sync(now=ts_of(2026, 1, 1))
    check("sync added 3", r1["added"] == 3 and r1["total"] == 3, r1)
    tasks = {t["id"]: t for t in reminders.list_tasks()}
    bday = next((t for t in tasks.values() if t.get("occasion") == "birthday" and not t.get("lunar")), None)
    anniv = next((t for t in tasks.values() if t.get("occasion") == "anniversary"), None)
    lunar = next((t for t in tasks.values() if t.get("lunar")), None)
    check("sync birthday greg", bday and bday["month"] == 2 and bday["day"] == 12 and
          bday["id"].startswith("mem_") and bday["screen"] == "birthday", bday)
    check("sync anniversary", anniv and anniv["month"] == 5 and anniv["day"] == 20, anniv)
    check("sync lunar", lunar and lunar["month"] == 3 and lunar["day"] == 3 and lunar["lunar"] is True, lunar)
    check("sync pref ignored", len([t for t in tasks.values() if t.get("source_memory_id")]) == 3)
    r2 = anniversary.sync(now=ts_of(2026, 1, 1))
    check("sync idempotent", r2 == {"added": 0, "updated": 0, "removed": 0, "total": 3}, r2)

    reminders.update_task(bday["id"], {"enabled": False, "time": "07:30"})
    anniv_item = next(it for it in memory.list_items() if "纪念日" in it["text"])
    memory.update(anniv_item["id"], {"text": "纪念日是六月一号"})
    r3 = anniversary.sync(now=ts_of(2026, 1, 1))
    after = {t["id"]: t for t in reminders.list_tasks()}
    check("sync update changed date", r3["updated"] == 1 and after[anniv["id"]]["month"] == 6 and
          after[anniv["id"]]["day"] == 1, r3)
    check("user toggle/time preserved on idempotent sync", after[bday["id"]]["enabled"] is False and
          after[bday["id"]]["time"] == "07:30")

    custom = reminders.add_task({"kind": "once", "in_minutes": 30, "message": "D3测试自定义"})
    n = reminders.delete_custom()
    left = [t["id"] for t in reminders.list_tasks()]
    check("delete_custom keeps synced", n == 1 and custom["id"] not in left and
          bday["id"] in left and len(left) == 5, (n, left))

    memory.delete(anniv_item["id"])
    r4 = anniversary.sync(now=ts_of(2026, 1, 1))
    left = [t["id"] for t in reminders.list_tasks()]
    check("sync removes deleted memory task", r4["removed"] == 1 and anniv["id"] not in left, r4)


def test_brain_helpers():
    desc = brain._reminder_task_desc({"kind": "annual", "month": 2, "day": 12, "time": "09:00",
                                      "lunar": False, "title": "生日提醒"})
    check("desc annual", "每年公历2月12日 09:00生日提醒" == desc, desc)
    check("ASR prompt 常用日程", "常用日程：每天八点提醒我吃药" in brain.ASR_PROMPT)
    check("echo marks 常用日程", "常用日程" in brain._ASR_ECHO_MARKS)
    now = ts_of(2026, 12, 20, 10, 0)
    check("fmt today", brain._fmt_at_label(ts_of(2026, 12, 20, 15, 30), now) == "今天15:30")
    check("fmt tomorrow", brain._fmt_at_label(ts_of(2026, 12, 21, 8, 5), now) == "明天08:05")
    check("fmt date", brain._fmt_at_label(ts_of(2027, 1, 3, 9, 0), now) == "1月3日09:00")


if __name__ == "__main__":
    test_parse_voice()
    test_annual_scheduler()
    test_memory_sync()
    test_brain_helpers()
    print("\n%d failed" % len(FAIL))
    if FAIL:
        print("FAILED:", FAIL)
        sys.exit(1)
    print("ALL PASSED")
