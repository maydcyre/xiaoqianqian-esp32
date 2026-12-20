# -*- coding: utf-8 -*-
"""HTTP smoke test for A3/A4 reminders endpoints + /text voice routing (live brain)."""
import json
import sys
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8000"
fails = []


def check(name, cond, detail=""):
    if cond:
        print("PASS", name, detail)
    else:
        fails.append(name)
        print("FAIL", name, detail)


def req(method, path, data=None, timeout=90):
    hdr = {}
    body = None
    if data is not None:
        if isinstance(data, (bytes, bytearray)):
            body = bytes(data)
        elif isinstance(data, str):
            body = data.encode("utf-8")
            hdr["Content-Type"] = "text/plain; charset=utf-8"
        else:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            hdr["Content-Type"] = "application/json; charset=utf-8"
    r = urllib.request.Request(BASE + path, data=body, headers=hdr, method=method)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"raw": raw}


# wait for brain
for _ in range(60):
    try:
        code, st = req("GET", "/status", timeout=3)
        if code == 200 and st.get("ok"):
            break
    except Exception:
        time.sleep(1)
else:
    print("FAIL brain not reachable")
    sys.exit(1)

board_online = bool(st.get("online"))
print("status: online=%s sleeping=%s voice=%s city=%s" % (
    st.get("online"), st.get("sleeping"), st.get("voice"), st.get("city")))

req("GET", "/hello")
time.sleep(0.8)

# ---------- 1. GET /reminders defaults ----------
code, j = req("GET", "/reminders")
tasks = j.get("tasks", [])
by_id = {t["id"]: t for t in tasks}
check("GET /reminders ok", code == 200 and j.get("ok") and j.get("today"))
check("builtin sedentary seeded", "care_sedentary" in by_id, list(by_id))
check("builtin offwork seeded", "care_offwork" in by_id, list(by_id))
sed0 = dict(by_id["care_sedentary"])
off0 = dict(by_id["care_offwork"])
base_synced = sorted(t["id"] for t in tasks if t.get("source_memory_id"))
print("memory-synced tasks:", base_synced)
check("sedentary defaults", sed0.get("kind") == "interval" and sed0.get("screen") == "tea" and
      sed0.get("start") == "09:00" and sed0.get("end") == "22:00", sed0)
check("offwork defaults", off0.get("kind") == "daily" and off0.get("screen") == "angry" and
      off0.get("repeat_min") == 20, off0)

# ---------- 2. voice routing via /text ----------
code, r = req("POST", "/text", {"text": "十分钟后提醒我喝水"})
rem = r.get("reminder") or {}
task = rem.get("task") or {}
check("/text once kind", code == 200 and r.get("kind") == "reminder" and rem.get("mode") == "once", r.get("kind"))
check("/text once reply", "10分钟" in (r.get("reply") or "") and "喝水" in (r.get("reply") or ""), r.get("reply"))
check("/text once audio", bool(r.get("audios")), r.get("audios"))
check("/text once task", task.get("kind") == "once" and task.get("message") == "喝水" and
      abs(task.get("at", 0) - (time.time() + 600)) < 15, task)

code, r = req("POST", "/text", {"text": "我的提醒有哪些"})
rem = r.get("reminder") or {}
check("/text list", r.get("kind") == "reminder" and rem.get("mode") == "list" and
      "提醒" in (r.get("reply") or ""), r.get("reply"))

code, r = req("POST", "/text", {"text": "来一个25分钟的番茄钟"})
rem = r.get("reminder") or {}
pom = rem.get("task") or {}
check("/text pomodoro start", rem.get("mode") == "pomodoro_start" and pom.get("kind") == "pomodoro" and
      pom.get("minutes") == 25 and "25" in (r.get("reply") or ""), rem.get("mode"))
code, r = req("POST", "/text", {"text": "开始番茄钟"})
check("/text pomodoro already running", (r.get("reminder") or {}).get("already") is True, r.get("reply"))
code, r = req("POST", "/text", {"text": "结束番茄钟"})
check("/text pomodoro stop", (r.get("reminder") or {}).get("stopped") == 1, r.get("reply"))
code, r = req("POST", "/text", {"text": "取消所有提醒"})
check("/text cancel custom", (r.get("reminder") or {}).get("mode") == "cancel" and
      (r.get("reminder") or {}).get("removed") == 1, r.get("reply"))
code, j = req("GET", "/reminders")
ids = [t["id"] for t in j.get("tasks", [])]
check("only builtins (+synced) remain after cancel",
      sorted(ids) == sorted(["care_offwork", "care_sedentary"] + base_synced), ids)

# ---------- 2b. D3 proactive voice: daily / interval / absolute once / annual ----------
code, r = req("POST", "/text", {"text": "每天八点提醒我吃药"})
rem = r.get("reminder") or {}
task = rem.get("task") or {}
check("D3 /text daily med", code == 200 and r.get("kind") == "reminder" and
      rem.get("mode") == "daily" and task.get("kind") == "daily" and task.get("time") == "08:00" and
      task.get("message") == "吃药" and task.get("screen") == "med" and bool(r.get("audios")),
      (rem.get("mode"), task, r.get("reply")))
check("D3 reply daily", "每天" in (r.get("reply") or "") and "吃药" in (r.get("reply") or ""),
      r.get("reply"))

code, r = req("POST", "/text", {"text": "每隔30分钟提醒我站起来活动"})
rem = r.get("reminder") or {}
task = rem.get("task") or {}
check("D3 /text interval", rem.get("mode") == "interval" and task.get("kind") == "interval" and
      task.get("minutes") == 30 and task.get("message") == "站起来活动" and task.get("screen") == "schedule",
      (rem.get("mode"), task, r.get("reply")))

code, r = req("POST", "/text", {"text": "明天早上九点提醒我开会"})
rem = r.get("reminder") or {}
task = rem.get("task") or {}
import datetime as _dt
_tom = _dt.date.today() + _dt.timedelta(days=1)
check("D3 /text once tomorrow 9", rem.get("mode") == "once" and task.get("kind") == "once" and
      task.get("message") == "开会" and
      _dt.datetime.fromtimestamp(task.get("at", 0)).strftime("%Y-%m-%d %H:%M") ==
      _tom.strftime("%Y-%m-%d") + " 09:00", (rem.get("mode"), task, r.get("reply")))
check("D3 reply once", "明天" in (r.get("reply") or "") and "09:00" in (r.get("reply") or "") and
      "开会" in (r.get("reply") or ""), r.get("reply"))

code, r = req("POST", "/text", {"text": "农历三月初三提醒我过生日"})
rem = r.get("reminder") or {}
task = rem.get("task") or {}
check("D3 /text lunar annual", rem.get("mode") == "annual" and task.get("kind") == "annual" and
      task.get("lunar") is True and task.get("month") == 3 and task.get("day") == 3 and
      task.get("occasion") == "birthday" and task.get("screen") == "birthday" and bool(task.get("next_date")),
      (rem.get("mode"), task, r.get("reply")))
check("D3 reply lunar", "农历3月3日" in (r.get("reply") or ""), r.get("reply"))

code, r = req("POST", "/text", {"text": "2月12号提醒我生日"})
rem = r.get("reminder") or {}
task = rem.get("task") or {}
check("D3 /text greg annual default", rem.get("mode") == "annual" and task.get("kind") == "annual" and
      task.get("lunar") is False and task.get("month") == 2 and task.get("day") == 12 and
      task.get("occasion") == "birthday" and task.get("time") == "09:00", (task, r.get("reply")))
check("D3 reply greg", "每年公历2月12日" in (r.get("reply") or ""), r.get("reply"))

code, r = req("POST", "/text", {"text": "我的提醒有哪些"})
reply = r.get("reply") or ""
check("D3 list mentions new tasks", "每天" in reply and "每年" in reply, reply)
code, r = req("POST", "/text", {"text": "取消所有提醒"})
check("D3 cancel removes 5", (r.get("reminder") or {}).get("mode") == "cancel" and
      (r.get("reminder") or {}).get("removed") == 5, r.get("reminder"))
code, j = req("GET", "/reminders")
ids = [t["id"] for t in j.get("tasks", [])]
check("D3 only builtins (+synced) after cancel 2",
      sorted(ids) == sorted(["care_offwork", "care_sedentary"] + base_synced), ids)

for text, want_kind in (("明天天气怎么样", "weather"), ("放首歌", "song")):
    code, r = req("POST", "/text", {"text": text})
    check("/text no steal: %s" % text, r.get("kind") != "reminder", r.get("kind"))
code, r = req("POST", "/text", {"text": "提醒我一下明天要开会"})
check("/text no false once", r.get("kind") != "reminder", r.get("kind"))

# ---------- 3. CRUD APIs ----------
code, j = req("POST", "/reminders/add", {"kind": "daily", "time": "08:00", "title": "吃药",
                                         "message": "该吃药啦"})
daily = j.get("task") or {}
check("POST add daily", code == 200 and j.get("ok") and daily.get("kind") == "daily", daily.get("id"))
code, j = req("POST", "/reminders/add", {"kind": "weird"})
check("POST add bad kind 400", code == 400 and not j.get("ok"), j.get("err"))
code, j = req("POST", "/reminders/add", {"kind": "interval", "minutes": 30, "start": "09:00"})
check("POST add half window 400", code == 400, j.get("err"))
code, j = req("POST", "/reminders/add", {"kind": "once", "in_minutes": -5})
check("POST add bad once 400", code == 400, j.get("err"))
code, j = req("POST", "/reminders/add", {"kind": "once", "in_minutes": 5, "screen": "lol"})
check("POST add bad screen 400", code == 400, j.get("err"))

code, j = req("POST", "/reminders/add", {"kind": "annual", "month": 5, "day": 20, "time": "15:00",
                                         "occasion": "anniversary"})
ann = j.get("task") or {}
check("D3 POST add annual", code == 200 and j.get("ok") and ann.get("kind") == "annual" and
      ann.get("screen") == "anniversary" and ann.get("month") == 5 and ann.get("day") == 20 and
      str(ann.get("next_date") or "").endswith("-05-20"), ann)
code, j = req("POST", "/reminders/add", {"kind": "annual", "month": 13, "day": 1})
check("D3 annual bad month 400", code == 400 and "月份" in (j.get("err") or ""), j.get("err"))
code, j = req("POST", "/reminders/add", {"kind": "annual", "month": 3, "day": 31, "lunar": True})
check("D3 annual bad lunar day 400", code == 400, j.get("err"))
code, j = req("POST", "/reminders/add", {"kind": "annual", "month": 2, "day": 29, "occasion": "birthday"})
feb29 = j.get("task") or {}
check("D3 annual feb29 allowed", code == 200 and feb29.get("day") == 29, feb29)
req("POST", "/reminders/delete", {"id": feb29.get("id")})
code, j = req("POST", "/reminders/update", {"id": ann.get("id"), "month": 6, "day": 1,
                                            "time": "10:30", "occasion": "custom"})
t = j.get("task") or {}
check("D3 update annual", code == 200 and t.get("month") == 6 and t.get("day") == 1 and
      t.get("time") == "10:30" and t.get("screen") == "schedule", t)
code, j = req("POST", "/reminders/fire", {"id": ann.get("id")})
check("D3 fire annual schedule", code == 200 and j.get("ok") and j.get("screen") == "schedule" and
      bool(j.get("audios")), j.get("reply"))
req("POST", "/reminders/delete", {"id": ann.get("id")})

code, j = req("POST", "/reminders/update", {"id": daily.get("id"), "time": "08:30"})
check("POST update daily time", code == 200 and (j.get("task") or {}).get("time") == "08:30", j.get("task"))
code, j = req("POST", "/reminders/update", {"id": "nope", "enabled": False})
check("POST update missing 404", code == 404, j.get("err"))
code, j = req("POST", "/reminders/update", {"id": daily.get("id"), "repeat_min": 999})
check("POST update bad repeat 400", code == 400, j.get("err"))

code, j = req("POST", "/reminders/delete", {"id": "care_sedentary"})
check("POST delete builtin 400", code == 400 and "内置" in (j.get("err") or ""), j.get("err"))
code, j = req("POST", "/reminders/delete", {"id": daily.get("id")})
check("POST delete custom", code == 200 and j.get("ok"), j.get("ok"))
code, j = req("POST", "/reminders/delete", {"id": daily.get("id")})
check("POST delete missing 404", code == 404, j.get("err"))

# ---------- 4. builtin updates + dismiss, then restore ----------
code, j = req("POST", "/reminders/update", {"id": "care_sedentary", "enabled": False,
                                            "minutes": 45, "start": "10:00", "end": "18:00"})
t = j.get("task") or {}
check("POST update sedentary", code == 200 and t.get("enabled") is False and t.get("minutes") == 45 and
      t.get("start") == "10:00" and t.get("end") == "18:00", t)
code, j = req("POST", "/reminders/update", {"id": "care_sedentary", "enabled": True,
                                            "minutes": sed0.get("minutes"), "start": sed0.get("start"),
                                            "end": sed0.get("end")})
t = j.get("task") or {}
check("restore sedentary", code == 200 and t.get("enabled") == sed0.get("enabled") and
      t.get("minutes") == sed0.get("minutes") and t.get("start") == sed0.get("start") and
      t.get("end") == sed0.get("end"), t)

code, j = req("POST", "/reminders/dismiss", {"id": "care_offwork"})
t = j.get("task") or {}
today = time.strftime("%Y-%m-%d")
check("POST dismiss offwork", code == 200 and t.get("dismiss_date") == today, t.get("dismiss_date"))
code, j = req("POST", "/reminders/dismiss", {"id": "nope"})
check("POST dismiss missing 404", code == 404, j.get("err"))
# restore: toggle off then on (clears dismiss_date and re-arms)
req("POST", "/reminders/update", {"id": "care_offwork", "enabled": False})
code, j = req("POST", "/reminders/update", {"id": "care_offwork", "enabled": off0.get("enabled"),
                                            "time": off0.get("time")})
t = j.get("task") or {}
check("restore offwork", code == 200 and t.get("enabled") == off0.get("enabled") and
      t.get("time") == off0.get("time") and t.get("dismiss_date") == "", t)

# ---------- 5. fire + push ----------
code, j = req("POST", "/reminders/fire", {"id": "care_offwork"})
check("POST fire offwork", code == 200 and j.get("ok") and j.get("screen") == "angry" and
      bool(j.get("audios")) and "加班" in (j.get("reply") or ""), j.get("reply"))
check("POST fire delivered matches online", j.get("delivered") == (board_online and not st.get("sleeping")),
      j.get("delivered"))
code, j = req("POST", "/reminders/fire", {"id": "nope"})
check("POST fire missing 404", code == 404, j.get("err"))

code, j = req("POST", "/reminders/push", {"text": "我做完了，快来看看！", "screen": "tea"})
check("POST push ok", code == 200 and j.get("ok") and j.get("screen") == "tea" and
      bool(j.get("audios")), j.get("reply"))
check("POST push delivered matches online", j.get("delivered") == (board_online and not st.get("sleeping")),
      j.get("delivered"))
code, j = req("POST", "/reminders/push", {"text": "", "screen": ""})
check("POST push empty 400", code == 400, j.get("err"))
code, j = req("POST", "/reminders/push", {"text": "hi", "screen": "lol"})
check("POST push bad screen 400", code == 400, j.get("err"))
code, j = req("POST", "/reminders/push", {"text": "该喝水啦，用户。", "screen": "water"})
check("D3 push new screen tag", code == 200 and j.get("ok") and j.get("screen") == "water" and
      bool(j.get("audios")), j.get("screen"))
code, j = req("POST", "/reminders/push", "纯文本播报测试")
check("POST push plain text", code == 200 and j.get("ok") and j.get("reply") == "纯文本播报测试", j.get("reply"))

req("GET", "/hello")
code, j = req("GET", "/reminders")
ids = [t["id"] for t in j.get("tasks", [])]
check("cleanup: only builtins (+synced) left",
      sorted(ids) == sorted(["care_offwork", "care_sedentary"] + base_synced), ids)
print("brief:", j.get("brief"))

print("\n%s (%d failed)" % ("ALL PASSED" if not fails else "FAILED", len(fails)))
sys.exit(1 if fails else 0)
