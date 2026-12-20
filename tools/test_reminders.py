# -*- coding: utf-8 -*-
"""Unit tests for server/reminders.py (scheduler, CRUD, voice parsing)."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))
import reminders  # noqa: E402

tmp = tempfile.mkdtemp(prefix="rem-test-")
reminders.DATA = Path(tmp) / "reminders.json"

fails = []


def check(name, cond, detail=""):
    if cond:
        print("PASS", name, detail)
    else:
        fails.append(name)
        print("FAIL", name, detail)


T0 = 1766100000.0  # arbitrary fixed epoch; we only use relative math
# pick a known local time: 2026-12-19 10:00:00 local
import time as _time
T0 = _time.mktime((2026, 12, 19, 10, 0, 0, 0, 0, -1))


def at(h, m=0, day=19):
    return _time.mktime((2026, 12, day, h, m, 0, 0, 0, -1))


# 1. seeding defaults + persistence
tasks = reminders.list_tasks()
ids = [t["id"] for t in tasks]
check("defaults seeded", reminders.SEDENTARY_ID in ids and reminders.OFFWORK_ID in ids, ids)
check("data file written", reminders.DATA.is_file())
reloaded = reminders.list_tasks()
check("defaults stable after reload", len(reloaded) == 2, len(reloaded))

# 2. once task fires exactly once
t_once = reminders.add_task({"kind": "once", "in_minutes": 10, "message": "喝水", "title": "喝水"},
                            now=T0)
check("once add", t_once["id"] and abs(t_once["at"] - (T0 + 600)) < 1, t_once)
due = reminders.pick_due(now=T0 + 599, can_deliver=True)
check("once not yet", all(d["id"] != t_once["id"] for d in due), due)
due = reminders.pick_due(now=T0 + 600, can_deliver=True)
ev = next((d for d in due if d["id"] == t_once["id"]), None)
check("once fires at due", ev is not None, due)
check("once line", reminders.pick_line(ev) == "喝水", reminders.pick_line(ev))
due = reminders.pick_due(now=T0 + 601, can_deliver=True)
check("once fires only once", all(d["id"] != t_once["id"] for d in due), due)
_t1 = reminders.get_task(t_once["id"])
check("once fired flag", _t1["fired"] is True)
check("once auto-cancelled after firing", _t1["enabled"] is False and due is not None, _t1)
check("once no longer counted enabled", reminders.brief()["enabled"] == 2, reminders.brief())

# legacy spent once task (fired + enabled) gets auto-cancelled on load
import json as _json
_data = _json.loads(reminders.DATA.read_text(encoding="utf-8"))
for _t in _data["tasks"]:
    if _t["id"] == t_once["id"]:
        _t["enabled"] = True
reminders.DATA.write_text(_json.dumps(_data, ensure_ascii=False, indent=1), encoding="utf-8")
_t2 = reminders.get_task(t_once["id"])
check("legacy spent once auto-disabled on load", _t2["fired"] is True and _t2["enabled"] is False, _t2)
check("migration persisted", _json.loads(reminders.DATA.read_text(encoding="utf-8"))["tasks"][
    [x["id"] for x in _json.loads(reminders.DATA.read_text(encoding="utf-8"))["tasks"]].index(t_once["id"])
]["enabled"] is False)

# 3. once not delivered -> waits, but expires after 6h
t_o2 = reminders.add_task({"kind": "once", "in_minutes": 2, "message": "开会"}, now=T0)
due = reminders.pick_due(now=T0 + 120, can_deliver=False)
check("once offline not consumed", all(d["id"] != t_o2["id"] for d in due) and
      not reminders.get_task(t_o2["id"])["fired"])
due = reminders.pick_due(now=T0 + 130, can_deliver=True)
check("once offline fires when online", any(d["id"] == t_o2["id"] for d in due))
check("once offline-fired auto-cancelled", reminders.get_task(t_o2["id"])["enabled"] is False)
t_o3 = reminders.add_task({"kind": "once", "in_minutes": 1, "message": "关火"}, now=T0)
due = reminders.pick_due(now=T0 + 60 + 7 * 3600, can_deliver=False)
check("once stale expires silently", all(d["id"] != t_o3["id"] for d in due) and
      reminders.get_task(t_o3["id"])["fired"])
check("once stale auto-cancelled", reminders.get_task(t_o3["id"])["enabled"] is False)
t_o4 = reminders.add_task({"kind": "once", "in_minutes": 5, "message": "倒水"}, now=T0)
reminders.dismiss(t_o4["id"], now=T0 + 10)
_t4 = reminders.get_task(t_o4["id"])
check("once dismissed cancels", _t4["fired"] is True and _t4["enabled"] is False, _t4)
check("once dismissed never fires", all(d["id"] != t_o4["id"] for d in
      reminders.pick_due(now=T0 + 300, can_deliver=True)))

# 4. interval sedentary: active window 09:00-22:00, every 60 min
reminders.update_task(reminders.SEDENTARY_ID, {"minutes": 60}, now=at(10, 0))
sed = reminders.get_task(reminders.SEDENTARY_ID)
check("sedentary defaults", sed["minutes"] == 60 and sed["start"] == "09:00" and sed["end"] == "22:00")
# 10:00 inside window, next_at already 11:00 from the update above
due = reminders.pick_due(now=at(10, 0), can_deliver=True)
check("sedentary not early at 10:00", all(d["id"] != reminders.SEDENTARY_ID for d in due))
sed = reminders.get_task(reminders.SEDENTARY_ID)
check("sedentary next_at 11:00", abs(sed["next_at"] - at(11, 0)) < 1, sed["next_at"])
due = reminders.pick_due(now=at(10, 59), can_deliver=True)
check("sedentary not early", all(d["id"] != reminders.SEDENTARY_ID for d in due))
due = reminders.pick_due(now=at(11, 0), can_deliver=True)
ev = next((d for d in due if d["id"] == reminders.SEDENTARY_ID), None)
check("sedentary fires at 11:00", ev is not None, due)
check("sedentary pool line", bool(ev) and reminders.pick_line(ev) in reminders.POOLS["sedentary"],
      reminders.pick_line(ev) if ev else None)
check("sedentary screen tea", bool(ev) and reminders.pick_screen(ev) == "tea")
due = reminders.pick_due(now=at(11, 0), can_deliver=True)
check("sedentary no double fire", all(d["id"] != reminders.SEDENTARY_ID for d in due))
# offline at 12:00 -> not consumed, fires when board back
due = reminders.pick_due(now=at(12, 0), can_deliver=False)
check("sedentary offline skipped", all(d["id"] != reminders.SEDENTARY_ID for d in due))
due = reminders.pick_due(now=at(12, 1), can_deliver=True)
check("sedentary fires after back online", any(d["id"] == reminders.SEDENTARY_ID for d in due))
# after 22:00 window closes -> next_at tomorrow 10:00
due = reminders.pick_due(now=at(22, 5), can_deliver=True)
check("sedentary quiet after 22:00", all(d["id"] != reminders.SEDENTARY_ID for d in due))
sed = reminders.get_task(reminders.SEDENTARY_ID)
check("sedentary next_at tomorrow 10:00",
      abs(sed["next_at"] - at(10, 0, day=20)) < 1, _time.strftime("%m-%d %H:%M", _time.localtime(sed["next_at"])))
due = reminders.pick_due(now=at(9, 30, day=20), can_deliver=True)
check("sedentary silent at 09:30 next day", all(d["id"] != reminders.SEDENTARY_ID for d in due))
due = reminders.pick_due(now=at(10, 0, day=20), can_deliver=True)
check("sedentary fires 10:00 next day", any(d["id"] == reminders.SEDENTARY_ID for d in due))

# 5. daily offwork: 21:30, repeats every 20 min until dismissed / window end
# (re-arm for day 20; earlier ticks at 22:05 legitimately caught up today's offwork)
reminders.update_task(reminders.OFFWORK_ID, {"time": "21:30"}, now=at(10, 0, day=20))
off = reminders.get_task(reminders.OFFWORK_ID)
check("offwork defaults", off["time"] == "21:30" and off["repeat_min"] == 20)
due = reminders.pick_due(now=at(21, 29, day=20), can_deliver=True)
check("offwork not early", all(d["id"] != reminders.OFFWORK_ID for d in due))
due = reminders.pick_due(now=at(21, 30, day=20), can_deliver=True)
ev = next((d for d in due if d["id"] == reminders.OFFWORK_ID), None)
check("offwork fires 21:30", ev is not None, due)
check("offwork line", bool(ev) and reminders.pick_line(ev) in reminders.POOLS["offwork"])
check("offwork screen angry", bool(ev) and reminders.pick_screen(ev) == "angry")
due = reminders.pick_due(now=at(21, 40, day=20), can_deliver=True)
check("offwork waits repeat", all(d["id"] != reminders.OFFWORK_ID for d in due))
due = reminders.pick_due(now=at(21, 50, day=20), can_deliver=True)
check("offwork repeats after 20m", any(d["id"] == reminders.OFFWORK_ID for d in due))
reminders.dismiss(reminders.OFFWORK_ID, now=at(21, 55, day=20))
due = reminders.pick_due(now=at(22, 20, day=20), can_deliver=True)
check("offwork dismissed today silent", all(d["id"] != reminders.OFFWORK_ID for d in due))
due = reminders.pick_due(now=at(21, 30, day=21), can_deliver=True)
check("offwork fires next day", any(d["id"] == reminders.OFFWORK_ID for d in due))
# window expiry (4h)
due = reminders.pick_due(now=at(1, 40, day=23), can_deliver=True)
check("offwork quiet in early morning", all(d["id"] != reminders.OFFWORK_ID for d in due))

# 6. custom daily: once per day only (repeat_min=0)
td = reminders.add_task({"kind": "daily", "time": "08:00", "message": "吃药"}, now=T0)
check("custom daily added after time won't fire today",
      all(d["id"] != td["id"] for d in reminders.pick_due(now=at(9, 0), can_deliver=True)))
due = reminders.pick_due(now=at(8, 0, day=20), can_deliver=True)
check("custom daily fires next day", any(d["id"] == td["id"] for d in due))
due = reminders.pick_due(now=at(8, 5, day=20), can_deliver=True)
check("custom daily no repeat", all(d["id"] != td["id"] for d in due))

# 7. pomodoro phases
pom = reminders.add_task({"kind": "pomodoro", "minutes": 25, "rest": 5}, now=T0)
check("pomodoro fields", pom["phase"] == "work" and abs(pom["next_at"] - (T0 + 1500)) < 1, pom)
due = reminders.pick_due(now=T0 + 1500, can_deliver=True)
ev = next((d for d in due if d["id"] == pom["id"]), None)
check("pomodoro focus fires", ev is not None and ev.get("phase_fired") == "focus", ev)
check("pomodoro focus line", ev and reminders.pick_line(ev) in reminders.POOLS["focus_done"])
check("pomodoro focus screen", ev and reminders.pick_screen(ev) == "tea")
check("pomodoro now resting", reminders.get_task(pom["id"])["phase"] == "rest")
due = reminders.pick_due(now=T0 + 1500 + 300, can_deliver=True)
ev = next((d for d in due if d["id"] == pom["id"]), None)
check("pomodoro break fires", ev is not None and ev.get("phase_fired") == "break", ev)
check("pomodoro break line", ev and reminders.pick_line(ev) in reminders.POOLS["break_done"])
check("pomodoro break screen none", ev and reminders.pick_screen(ev) == "")
check("pomodoro back to work", reminders.get_task(pom["id"])["phase"] == "work")
due = reminders.pick_due(now=T0 + 1500 + 300 + 1500, can_deliver=True)
check("pomodoro cycles", any(d["id"] == pom["id"] for d in due))

# 8. update / delete / validation
upd = reminders.update_task(reminders.SEDENTARY_ID, {"minutes": 45}, now=T0)
check("update sedentary minutes", upd["minutes"] == 45 and abs(upd["next_at"] - (T0 + 2700)) < 1, upd)
try:
    reminders.delete_task(reminders.SEDENTARY_ID)
    check("builtin delete rejected", False)
except ValueError as e:
    check("builtin delete rejected", "内置" in str(e), str(e))
check("custom delete ok", reminders.delete_task(td["id"]) is True)
check("delete missing false", reminders.delete_task("nope") is False)
for bad, frag in (({"kind": "daily", "time": "25:99"}, "时间"),
                  ({"kind": "interval", "minutes": 0}, "分钟"),
                  ({"kind": "interval", "minutes": 30, "start": "09:00"}, "同时"),
                  ({"kind": "once", "in_minutes": -5}, "倒计时"),
                  ({"kind": "weird"}, "类型"),
                  ({"kind": "once", "in_minutes": 5, "screen": "lol"}, "表情")):
    try:
        reminders.add_task(bad, now=T0)
        check("reject bad %s" % bad.get("kind"), False)
    except ValueError as e:
        check("reject bad %s" % bad.get("kind"), frag in str(e), str(e))
# disable blocks firing
reminders.update_task(reminders.OFFWORK_ID, {"enabled": False}, now=T0)
due = reminders.pick_due(now=at(21, 30, day=22), can_deliver=True)
check("disabled offwork silent", all(d["id"] != reminders.OFFWORK_ID for d in due))
reminders.update_task(reminders.OFFWORK_ID, {"enabled": True}, now=T0)

# 9. voice parsing
cases = [
    ("十分钟后提醒我喝水", {"mode": "once", "seconds": 600, "message": "喝水"}),
    ("提醒我10分钟后喝水", {"mode": "once", "seconds": 600, "message": "喝水"}),
    ("过半小时之后提醒我收衣服", {"mode": "once", "seconds": 1800, "message": "收衣服"}),
    ("1小时后叫我关火", {"mode": "once", "seconds": 3600, "message": "关火"}),
    ("20分钟后提醒一下", {"mode": "once", "seconds": 1200, "message": ""}),
    ("来一个25分钟的番茄钟", {"mode": "pomodoro_start", "minutes": 25}),
    ("开始番茄钟", {"mode": "pomodoro_start", "minutes": 25}),
    ("结束番茄钟", {"mode": "pomodoro_stop"}),
    ("取消所有提醒", {"mode": "cancel"}),
    ("我的提醒有哪些", {"mode": "list"}),
    ("有哪些提醒", {"mode": "list"}),
]
for text, want in cases:
    got = reminders.parse_voice(text)
    check("parse %s" % text, got == want, got)
for text in ("明天天气怎么样", "你怎么不提醒我", "今天花了多少钱", "放首歌", "提醒我"):
    got = reminders.parse_voice(text)
    if text == "提醒我":
        check("parse %s (list-ish default okay)" % text, got is None or got.get("mode") in ("list", "once"), got)
    else:
        check("no false positive %s" % text, got is None, got)

check("fmt_span", reminders.fmt_span(600) == "10分钟" and reminders.fmt_span(3600) == "1小时" and
      reminders.fmt_span(90) == "1分30秒", reminders.fmt_span(90))
check("all_lines nonempty", len(reminders.all_lines()) >= 8)

print("\n%s (%d failed)" % ("ALL PASSED" if not fails else "FAILED", len(fails)))
sys.exit(1 if fails else 0)
