# -*- coding: utf-8 -*-
"""HTTP smoke test for D1 long-term memory endpoints + /text voice routing (live brain)."""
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

print("status: online=%s sleeping=%s mood=%s" % (st.get("online"), st.get("sleeping"), st.get("mood")))
req("GET", "/hello")
time.sleep(0.8)

code, j = req("GET", "/memory")
init_ids = [it["id"] for it in j.get("items", [])]
check("GET /memory ok", code == 200 and j.get("ok") and isinstance(j.get("items"), list) and
      "pref" in (j.get("kinds") or {}), j.get("count"))

try:
    # ---------- 1. voice routing via /text ----------
    code, r = req("POST", "/text", {"text": "记住我喜欢喝冰美式D1测试"})
    mem = r.get("memory") or {}
    item = mem.get("item") or {}
    check("/text add kind", code == 200 and r.get("kind") == "memory" and mem.get("mode") == "add" and
          not mem.get("dup"), r.get("kind"))
    check("/text add reply", "记住了" in (r.get("reply") or "") and "冰美式D1测试" in (r.get("reply") or ""),
          r.get("reply"))
    check("/text add audio", bool(r.get("audios")), r.get("audios"))
    check("/text add inferred pref", item.get("kind") == "pref" and
          item.get("text") == "我喜欢喝冰美式D1测试", item)

    code, r = req("POST", "/text", {"text": "记住我喜欢喝冰美式D1测试"})
    check("/text add duplicate", (r.get("memory") or {}).get("dup") is True and
          "早就记着" in (r.get("reply") or ""), r.get("reply"))

    code, r = req("POST", "/text", {"text": "记住我生日是五月二十号D1测试"})
    d_item = (r.get("memory") or {}).get("item", {})
    check("/text add date inferred", d_item.get("kind") == "date", d_item)
    code, jr = req("GET", "/reminders")
    synced = next((t for t in jr.get("tasks", []) if t.get("source_memory_id") == d_item.get("id")), None)
    check("D3 date memory auto-syncs annual task",
          synced is not None and synced.get("kind") == "annual" and synced.get("month") == 5 and
          synced.get("day") == 20 and synced.get("lunar") is False and
          synced.get("occasion") == "birthday" and synced.get("screen") == "birthday", synced)
    code, r = req("POST", "/text", {"text": "记一下我每天晚上十一点睡觉"})
    check("/text add routine inferred (not stolen by ledger)",
          r.get("kind") == "memory" and (r.get("memory") or {}).get("item", {}).get("kind") == "routine",
          (r.get("kind"), r.get("memory")))
    code, r = req("POST", "/text", {"text": "记住我对香菜过敏D1测试"})
    check("/text add pref inferred", (r.get("memory") or {}).get("item", {}).get("kind") == "pref",
          (r.get("memory") or {}).get("item"))

    code, r = req("POST", "/text", {"text": "你记得我什么"})
    n_total = len(init_ids) + 4
    check("/text list", r.get("kind") == "memory" and (r.get("memory") or {}).get("mode") == "list" and
          ("本小姐记着%d件事" % n_total) in (r.get("reply") or "") and
          "香菜过敏D1测试" in (r.get("reply") or "") and
          ("等%d件" % n_total) in (r.get("reply") or ""), r.get("reply"))

    code, r = req("POST", "/text", {"text": "记住"})
    check("/text add empty", r.get("kind") == "memory" and
          (r.get("memory") or {}).get("mode") == "add_empty", r.get("reply"))

    code, r = req("POST", "/text", {"text": "忘掉冰美式D1测试"})
    check("/text forget", r.get("kind") == "memory" and (r.get("memory") or {}).get("mode") == "forget" and
          (r.get("memory") or {}).get("removed") == 1 and "忘掉" in (r.get("reply") or ""),
          (r.get("memory"), r.get("reply")))
    code, r = req("POST", "/text", {"text": "你记得我什么"})
    check("/text list after forget", "冰美式D1测试" not in (r.get("reply") or ""), r.get("reply"))

    # other intents must not be stolen
    for text, want in (("十分钟后提醒我喝水", "reminder"), ("我的提醒有哪些", "reminder"),
                       ("放首歌", "song")):
        code, r = req("POST", "/text", {"text": text})
        check("/text no steal: %s" % text, r.get("kind") != "memory" and
              (r.get("kind") == want or want == "song" and r.get("kind") in ("song", "control")),
              r.get("kind"))
    req("POST", "/text", {"text": "取消所有提醒"})
    req("GET", "/hello")

    # ---------- 2. CRUD APIs ----------
    code, j = req("POST", "/memory/add", {"kind": "pref", "text": "D1测试 爱吃火锅"})
    item = j.get("item") or {}
    check("POST add", code == 200 and j.get("ok") and item.get("kind") == "pref" and
          item.get("source") == "web", item.get("id"))
    code, j = req("POST", "/memory/add", {"kind": "fact", "text": "D1测试 爱吃火锅"})
    check("POST add dup", code == 200 and j.get("dup") is True, j.get("dup"))
    code, j = req("POST", "/memory/add", {"kind": "pref", "text": ""})
    check("POST add empty 400", code == 400 and not j.get("ok"), j.get("err"))
    code, j = req("POST", "/memory/add", {"kind": "pref", "text": "测" * 61})
    check("POST add too long 400", code == 400, j.get("err"))
    code, j = req("POST", "/memory/add", "not json")
    check("POST add non-json 400", code == 400, j.get("err"))
    code, j = req("POST", "/memory/add", {"kind": "weird", "text": "D1测试 分类兜底"})
    check("POST add bad kind infers", code == 200 and (j.get("item") or {}).get("kind") == "fact",
          (j.get("item") or {}).get("kind"))

    code, j = req("POST", "/memory/update", {"id": item.get("id"), "text": "D1测试 爱吃麻辣火锅"})
    check("POST update text", code == 200 and (j.get("item") or {}).get("text") == "D1测试 爱吃麻辣火锅",
          j.get("item"))
    code, j = req("POST", "/memory/update", {"id": item.get("id"), "kind": "nope"})
    check("POST update bad kind 400", code == 400, j.get("err"))
    code, j = req("POST", "/memory/update", {"id": 999999, "text": "D1测试 不存在"})
    check("POST update missing 404", code == 404, j.get("err"))
    # find the date item id and try dup text
    code, j = req("GET", "/memory")
    date_item = next((x for x in j.get("items", []) if "五月二十号D1测试" in x.get("text", "")), None)
    check("date item exists from voice add", date_item is not None)
    code, j = req("POST", "/memory/update", {"id": item.get("id"), "text": date_item["text"]})
    check("POST update dup 400", code == 400, j.get("err"))
    code, j = req("POST", "/memory/delete", {"id": item.get("id")})
    check("POST delete", code == 200 and j.get("ok") and
          all(x["id"] != item.get("id") for x in j.get("items", [])), j.get("count"))
    code, j = req("POST", "/memory/delete", {"id": item.get("id")})
    check("POST delete missing 404", code == 404, j.get("err"))
    code, j = req("POST", "/memory/unknown", {})
    check("POST unknown 404", code == 404, j.get("err"))

    # ---------- 3. chat auto-extract (LLM path; tolerant of network fallback) ----------
    code, r = req("POST", "/text", {"text": "对了，我特别喜欢吃烤冷面D1测试"})
    code, j = req("GET", "/memory")
    auto = next((x for x in j.get("items", []) if "烤冷面D1测试" in x.get("text", "")), None)
    if r.get("kind") == "chat":
        check("chat auto-extract pref", auto is not None and auto.get("kind") == "pref" and
              auto.get("source") == "chat", auto)
    else:
        print("SKIP chat auto-extract (kind=%s llm_err=%s)" % (r.get("kind"), str(r.get("llm_err"))[:80]))
finally:
    # ---------- 4. cleanup: remove everything created during the test ----------
    code, j = req("GET", "/memory")
    for it in j.get("items", []):
        if it["id"] not in init_ids:
            req("POST", "/memory/delete", {"id": it["id"]})
    req("POST", "/reset")
    req("GET", "/hello")
    code, j = req("GET", "/memory")
    ids = [it["id"] for it in j.get("items", [])]
    check("cleanup: memory matches initial snapshot", sorted(ids) == sorted(init_ids), ids)
    print("memory count:", j.get("count"))
    code, jr = req("GET", "/reminders")
    rids = [t["id"] for t in jr.get("tasks", [])]
    if d_item.get("id") is not None:
        check("D3 deleted date memory removes synced task", ("mem_%d" % d_item["id"]) not in rids, rids)
    stale = [t["id"] for t in jr.get("tasks", [])
             if t.get("source_memory_id") is not None and t["source_memory_id"] not in init_ids]
    check("D3 no stale synced tasks", not stale, stale)

print("\n%s (%d failed)" % ("ALL PASSED" if not fails else "FAILED", len(fails)))
sys.exit(1 if fails else 0)
