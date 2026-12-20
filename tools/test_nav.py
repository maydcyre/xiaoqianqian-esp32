# -*- coding: utf-8 -*-
"""Host-side tests for E2 nav route planning via Amap (network mocked, no key quota)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server"))

import brain  # noqa: E402
import nav  # noqa: E402

fails = []


def check(name, cond, detail=""):
    if cond:
        print("PASS", name, detail)
    else:
        fails.append(name)
        print("FAIL", name, detail)


# ---------------- parse_route: positive ----------------
cases = [
    ("从家到公司怎么走", "家", "公司", "driving", "驾车"),
    ("从唐山到北京开车多久", "唐山", "北京", "driving", "驾车"),
    ("从学校到火车站坐公交", "学校", "火车站", "transit", "坐公交"),
    ("从唐山到北京步行多久", "唐山", "北京", "walking", "步行"),
    ("从家到公司骑车", "家", "公司", "walking", "骑行"),
    ("从A到B坐地铁", "A", "B", "transit", "坐公交"),
    ("请问从北京市朝阳区到上海浦东新区驾车要多久", "北京市朝阳区", "上海浦东新区", "driving", "驾车"),
    ("我想知道从唐山到北京怎么走", "唐山", "北京", "driving", "驾车"),
    ("从唐山到北京有多远", "唐山", "北京", "driving", "驾车"),
    ("从唐山到北京有多少公里", "唐山", "北京", "driving", "驾车"),
    ("从家到公交站怎么走", "家", "公交站", "driving", "驾车"),
    ("从家到步行街怎么走", "家", "步行街", "driving", "驾车"),
    ("唐山到北京开车多久", "唐山", "北京", "driving", "驾车"),
    ("家到公司怎么走", "家", "公司", "driving", "驾车"),
    ("帮我查一下从唐山到北京怎么走", "唐山", "北京", "driving", "驾车"),
    ("从家到公司去怎么走", "家", "公司", "driving", "驾车"),
]
for phrase, src, dst, mode, label in cases:
    p = nav.parse_route(phrase)
    check("parse: " + phrase,
          bool(p) and p["from"] == src and p["to"] == dst
          and p["mode"] == mode and p["label"] == label, repr(p))

# ---------------- parse_route: negatives / anti-steal ----------------
for phrase in (
    "提醒我明天从家到公司", "明天天气怎么样", "今天几号", "放首歌", "开灯", "关灯",
    "帮我搜一下马斯克是谁", "奶茶 22", "打车 28 块", "账本", "记账",
    "记住我喜欢喝冰美式", "你记得我什么", "我想去旅游", "周末去哪玩",
    "我在哪个地区", "我现在在保定", "北京天气", "今天有什么新闻", "贵州茅台股价",
    "来玩猜拳", "讲个笑话", "先去睡觉", "醒醒", "从唐山到北京", "从唐山到北京打卡",
    "我今天从早忙到晚", "我到家了开车", "从早到晚都在学习", "我八点到九点要开会",
    "从这里到那里怎么走", "从唐山到北京搜索一下", "把城市改成保定",
):
    p = nav.parse_route(phrase)
    check("not nav: " + phrase, p is None, repr(p))

# ---------------- formatters ----------------
check("distance m", nav.format_distance(950) == "950 米", nav.format_distance(950))
check("distance short km", nav.format_distance(3330) == "3.3 公里", nav.format_distance(3330))
check("distance long km", nav.format_distance(180000) == "180 公里", nav.format_distance(180000))
check("duration secs", nav.format_duration(45) == "不到 1 分钟", nav.format_duration(45))
check("duration mins", nav.format_duration(2700) == "45 分钟", nav.format_duration(2700))
check("duration hour", nav.format_duration(3600) == "1 小时", nav.format_duration(3600))
check("duration hours mins", nav.format_duration(8400) == "2 小时 20 分钟", nav.format_duration(8400))
check("duration zero", nav.format_duration(0) == "一小会儿", nav.format_duration(0))

# ---------------- mocks ----------------
GEO = {
    ("唐山", ""): ("118.175000,39.635000", "唐山市", "0315"),
    ("北京", ""): ("116.407000,39.904000", "北京市", "010"),
    ("秦皇岛", ""): ("119.600000,39.940000", "秦皇岛市", "0335"),
    ("保定", ""): ("115.464000,38.874000", "保定市", "0312"),
    ("学校", "唐山"): ("118.180000,39.630000", "唐山市", "0315"),
    ("火车站", "唐山"): ("118.190000,39.640000", "唐山市", "0315"),
    ("公司", "唐山"): ("118.200000,39.650000", "唐山市", "0315"),
}
calls = []


def fake_get_json(url, params):
    calls.append((url, dict(params)))
    if url == nav.GEO_URL:
        addr = params.get("address", "")
        city = params.get("city", "")
        hit = GEO.get((addr, city))
        if not hit:
            return {"status": "1", "geocodes": []}
        loc, cname, ccode = hit
        return {"status": "1", "geocodes": [{
            "location": loc, "city": cname, "citycode": ccode, "formatted_address": addr}]}
    if url == nav.DRIVING_URL:
        if params.get("destination") == "119.600000,39.940000":
            return {"status": "1", "route": {"paths": []}}
        return {"status": "1", "route": {"paths": [{
            "distance": "180000", "duration": "8400",
            "steps": [{"road": "京哈高速", "distance": "180000", "instruction": "沿京哈高速行驶"}]}]}}
    if url == nav.TRANSIT_URL:
        return {"status": "1", "route": {"transits": [{
            "distance": "12500", "duration": "2700", "cost": "45",
            "segments": [
                {"walking": {"distance": "300"}},
                {"bus": {"buslines": [{"name": "1路(火车站--市政府)"}]}},
                {"bus": {"buslines": [{"name": "地铁2号线(南湖--唐山站)"}]}},
            ]}]}}
    if url == nav.WALKING_URL:
        return {"status": "1", "route": {"paths": [{
            "distance": "1800", "duration": "1500",
            "steps": [{"road": "新华道", "distance": "1800", "instruction": "沿新华道向东步行"}]}]}}
    return {"status": "0", "info": "UNKNOWN_URL"}


orig_api_key = nav.api_key
orig_get_json = nav._get_json
orig_plan = nav.plan_route
orig_tts = brain.add_tts
orig_get_city = brain.settings.get_city
tts_calls = []
brain.add_tts = lambda result, reply, kind_tag="": (
    result.__setitem__("reply", reply), tts_calls.append(reply))

try:
    # ---------------- no key fallback ----------------
    nav.api_key = lambda: ""
    nav._get_json = lambda url, params: (_ for _ in ()).throw(AssertionError("network called without key"))
    nav.clear_cache()
    r = nav.plan_route("从唐山到北京开车多久", city="唐山")
    check("no key: structured fallback", r["ok"] is False and r["err"] == "no_key"
          and r["mode"] == "driving" and r["from"] == "唐山" and r["to"] == "北京"
          and r["reply"] == nav.NO_KEY_LINE, repr(r))
    check("no key: no network call", nav.NO_KEY_LINE == r["reply"])

    # ---------------- driving success + template ----------------
    nav.api_key = lambda: "test-key"
    nav._get_json = fake_get_json
    nav.clear_cache()
    calls.clear()
    r = nav.plan_route("从唐山到北京开车多久", city="唐山")
    want = "从唐山到北京，驾车大约 180 公里，2 小时 20 分钟，走京哈高速。"
    driving_want = want
    check("driving: success fields", r["ok"] is True and r["mode"] == "driving"
          and r["distance_m"] == 180000 and r["duration_s"] == 8400
          and r["summary"] == "京哈高速" and r["cached"] is False, repr(r))
    check("driving: reply template", r["reply"] == want, r["reply"])
    check("driving: city places geocoded raw", all(
        not p.get("city") for u, p in calls if u == nav.GEO_URL), repr(calls))

    # ---------------- cache ----------------
    n_calls = len(calls)
    r2 = nav.plan_route("从唐山到北京开车多久", city="唐山")
    check("cache: second call hits cache", r2["ok"] and r2["cached"] is True
          and r2["reply"] == want and len(calls) == n_calls, (r2.get("cached"), len(calls) - n_calls))
    r3 = nav.plan_route("从唐山到北京步行多久", city="唐山")
    check("cache: different mode misses cache", r3["ok"] and r3["mode"] == "walking"
          and r3["cached"] is False and len(calls) > n_calls, repr(r3.get("mode")))
    check("walking: reply template", r3["reply"] == "从唐山到北京，步行大约 25 分钟，全程 1.8 公里。",
          r3["reply"])

    # ---------------- transit local places + transfers ----------------
    nav.clear_cache()
    calls.clear()
    r = nav.plan_route("从学校到火车站坐公交", city="唐山")
    want = "从学校到火车站，坐公交大约 45 分钟，全程约 12.5 公里，坐1路，换乘1次。"
    check("transit: fields", r["ok"] is True and r["mode"] == "transit"
          and r["distance_m"] == 12500 and r["duration_s"] == 2700
          and r["transfers"] == 1 and r["first_line"] == "1路"
          and r["summary"] == "坐1路，换乘1次", repr(r))
    check("transit: reply template", r["reply"] == want, r["reply"])
    geo_cities = [p.get("city", "") for u, p in calls if u == nav.GEO_URL]
    check("transit: local places use current city", geo_cities == ["唐山", "唐山"], repr(geo_cities))
    transit_params = [p for u, p in calls if u == nav.TRANSIT_URL]
    check("transit: city params passed", len(transit_params) == 1
          and transit_params[0].get("city") == "0315"
          and transit_params[0].get("cityd") == "0315", repr(transit_params))

    # ---------------- home origin approximation ----------------
    nav.clear_cache()
    calls.clear()
    r = nav.plan_route("从家到公司怎么走", city="唐山")
    check("home origin: uses current city", r["ok"] is True and r["from"] == "家"
          and r["to"] == "公司" and r["mode"] == "driving", repr(r))
    geo_addrs = [(p.get("address"), p.get("city", "")) for u, p in calls if u == nav.GEO_URL]
    check("home origin: geocoded city center + local company",
          ("唐山", "") in geo_addrs and ("公司", "唐山") in geo_addrs, repr(geo_addrs))

    # ---------------- transit cost-only fallback ----------------
    got = nav._parse_transit({"route": {"transits": [{
        "cost": "45", "distance": "9000",
        "segments": [{"bus": {"buslines": [{"name": "5路(甲--乙)"}]}}],
    }]}})
    check("transit cost fallback (minutes)", got and got["duration_s"] == 2700
          and got["transfers"] == 0 and got["first_line"] == "5路"
          and got["summary"] == "坐5路，不用换乘", repr(got))

    # ---------------- address fail / no route / bad key / network scrub ----------------
    nav.clear_cache()
    r = nav.plan_route("从唐山到不存在的地方开车多久", city="唐山")
    check("address not found fallback", r["ok"] is False and r["err"] == "address"
          and "没找到" in r["reply"] and "不存在的地方" in r["reply"], repr(r))

    nav.clear_cache()
    r = nav.plan_route("从唐山到秦皇岛开车多久", city="唐山")
    check("no route fallback", r["ok"] is False and r["err"] == "no_route"
          and r["reply"] in nav.NO_ROUTE_LINES, repr(r))

    nav.clear_cache()
    nav._get_json = lambda url, params: {"status": "0", "info": "INVALID_USER_KEY"}
    r = nav.plan_route("从唐山到北京开车多久", city="唐山")
    check("invalid key fallback", r["ok"] is False and r["err"] == "bad_key"
          and r["reply"] == nav.BAD_KEY_LINE, repr(r))

    nav.clear_cache()
    nav.api_key = lambda: "super-secret-key"
    nav._get_json = lambda url, params: (_ for _ in ()).throw(
        RuntimeError("ConnectionError key=super-secret-key boom"))
    r = nav.plan_route("从唐山到北京开车多久", city="唐山")
    check("network fail fallback", r["ok"] is False and r["reply"] in nav.NET_FAIL_LINES, repr(r))
    check("network fail scrubs key", "super-secret-key" not in r["err"]
          and "***" in r["err"], repr(r.get("err")))

    # ---------------- brain routing (mocked TTS) ----------------
    brain.settings.get_city = lambda: "唐山"
    nav.api_key = lambda: ""
    nav.clear_cache()
    tts_calls.clear()
    r = brain.process_text("从家到公司怎么走")
    check("brain: no-key nav route", r["kind"] == "nav" and r["action"] == "none"
          and r["nav"]["mode"] == "driving" and r["nav"]["from"] == "家"
          and r["nav"]["to"] == "公司" and r["nav"]["err"] == "no_key"
          and r["reply"] == nav.NO_KEY_LINE and len(tts_calls) == 1, repr(r.get("nav")))
    check("brain: nav no mood/memory", "mood" not in r and "memory" not in r, repr(r.keys()))

    nav.api_key = lambda: "test-key"
    nav._get_json = fake_get_json
    nav.clear_cache()
    tts_calls.clear()
    r = brain.process_text("从唐山到北京开车多久")
    check("brain: nav success route", r["kind"] == "nav" and r["action"] == "none"
          and r["nav"]["ok"] is True and r["nav"]["distance_m"] == 180000
          and r["nav"]["duration_s"] == 8400 and r["nav"]["summary"] == "京哈高速"
          and r["reply"] == driving_want and "mood" not in r and len(tts_calls) == 1, repr(r.get("nav")))
    check("brain: nav timing recorded", isinstance(r.get("_timing", {}).get("nav"), int),
          repr(r.get("_timing")))

    nav.plan_route = lambda text, city=None: (_ for _ in ()).throw(AssertionError("nav should not run"))
    for phrase, expected in (("今天几号", "calendar"), ("我在哪个地区", "region"),
                             ("我想去旅游", "travel"), ("账本", "ledger")):
        r = brain.process_text(phrase)
        check("brain: existing intent not stolen: " + phrase,
              r.get("kind") != "nav" and r.get("kind") == expected, repr(r.get("kind")))

    # ---------------- ASR prompt / junk sync ----------------
    for s in ("从家到公司怎么走", "从唐山到北京开车多久", "从学校到火车站坐公交"):
        check("ASR_PROMPT has nav example: " + s, s in brain.ASR_PROMPT)
    check("ASR echo marks cover 常用出行", "常用出行" in brain._ASR_ECHO_MARKS)
finally:
    nav.api_key = orig_api_key
    nav._get_json = orig_get_json
    nav.plan_route = orig_plan
    brain.add_tts = orig_tts
    brain.settings.get_city = orig_get_city
    nav.clear_cache()

print("\n%s" % ("ALL PASS" if not fails else "FAILED: " + ", ".join(fails)))
sys.exit(1 if fails else 0)
