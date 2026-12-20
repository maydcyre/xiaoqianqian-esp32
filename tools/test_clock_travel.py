# -*- coding: utf-8 -*-
"""Unit tests for clock_qa (date/time/calendar) and travel (region/travel recs)."""
import datetime as dt
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))

import clock_qa
import travel
import brain

FAIL = []


def check(name, cond, extra=""):
    if cond:
        print("PASS", name)
    else:
        FAIL.append(name)
        print("FAIL", name, extra)


def test_clock():
    n1 = dt.datetime(2026, 12, 20, 10, 5)
    n2 = dt.datetime(2026, 1, 3, 0, 30)
    n3 = dt.datetime(2026, 7, 1, 12, 0)
    n4 = dt.datetime(2026, 7, 1, 18, 30)
    n5 = dt.datetime(2026, 7, 1, 13, 0)
    wd = clock_qa.WEEKDAYS[n1.weekday()]

    check("time 10:05", clock_qa.time_reply(n1) == "现在是上午10点05分。", clock_qa.time_reply(n1))
    check("time 00:30", clock_qa.time_reply(n2) == "现在是凌晨12点30分。", clock_qa.time_reply(n2))
    check("time 12:00", clock_qa.time_reply(n3) == "现在是中午12点整。", clock_qa.time_reply(n3))
    check("time 18:30", clock_qa.time_reply(n4) == "现在是晚上6点30分。", clock_qa.time_reply(n4))
    check("time 13:00", clock_qa.time_reply(n5) == "现在是下午1点整。", clock_qa.time_reply(n5))

    check("date reply", clock_qa.date_reply(n1) == "今天是2026年12月20日，%s。" % wd, clock_qa.date_reply(n1))
    check("parse 今天几号", clock_qa.parse("今天几号") == "date")
    check("parse 今天星期几", clock_qa.parse("今天星期几？") == "date")
    check("parse 今天周几", clock_qa.parse("今天周几呀") == "date")
    check("parse 今天几月几号", clock_qa.parse("今天几月几号") == "date")
    check("parse 今天是什么日子", clock_qa.parse("今天是什么日子") == "date")
    check("parse 今天日期", clock_qa.parse("今天日期") == "date")
    check("parse 现在几点", clock_qa.parse("现在几点了") == "time")
    check("parse 报时", clock_qa.parse("报时") == "time")
    check("parse 现在什么时间", clock_qa.parse("现在什么时间") == "time")
    check("parse 现在几月", clock_qa.parse("现在几月") == "month")
    check("parse 今年哪一年", clock_qa.parse("今年是哪一年") == "year")
    check("parse calendar", clock_qa.parse("看看这个月日历") == "calendar")
    check("block 你几点睡", clock_qa.parse("你几点睡") is None)
    check("block 现在几点睡", clock_qa.parse("现在几点睡") is None)
    check("block 几点下班", clock_qa.parse("几点下班") is None)
    check("none weather", clock_qa.parse("明天天气怎么样") is None)
    check("none chat", clock_qa.parse("我有点饿了") is None)
    check("none 放歌", clock_qa.parse("随便放首歌") is None)

    intent, reply, data = clock_qa.answer("现在几点了", now=n1)
    check("answer time", intent == "time" and "10点05分" in reply and data["time"] == "10:05")
    intent, reply, data = clock_qa.answer("今天几号", now=n1)
    check("answer date", intent == "date" and "2026年12月20日" in reply and data["weekday"] == wd)
    intent, reply, data = clock_qa.answer("看看这个月日历", now=n1)
    cal = data.get("calendar") or {}
    weeks = cal.get("weeks") or []
    check("answer calendar", intent == "calendar" and len(weeks) >= 4 and all(len(w) == 7 for w in weeks))
    check("calendar today", n1.day in [c for w in weeks for c in w])
    check("calendar days", max(c for w in weeks for c in w) == 31)
    check("calendar reply", "2026年12月" in reply and "还剩11天" in reply, reply)


def test_travel():
    check("region 我在哪个地区", travel.parse_region_query("我在哪个地区"))
    check("region 我现在在哪个城市", travel.parse_region_query("我现在在哪个城市"))
    check("region 我在哪", travel.parse_region_query("我在哪？"))
    check("region 我所在地区", travel.parse_region_query("我所在地区是哪里"))
    check("region neg 我在吃饭", not travel.parse_region_query("我在吃饭"))
    check("region neg 我在保定", not travel.parse_region_query("我在保定"))
    check("region neg 你去哪玩", not travel.parse_region_query("你去哪玩"))
    check("region neg 我在哪见过你", not travel.parse_region_query("我在哪见过你"))
    check("region reply", travel.region_reply("唐山市") == "你现在在唐山，本小姐记着呢。", travel.region_reply("唐山市"))
    check("region reply empty", "唐山" in travel.region_reply(""))

    check("travel 我想去旅游", travel.parse_travel("我想去旅游"))
    check("travel 周末去哪玩", travel.parse_travel("周末去哪玩"))
    check("travel 推荐个好玩的地方", travel.parse_travel("推荐个好玩的地方"))
    check("travel 想出去玩", travel.parse_travel("我想出去玩"))
    check("travel 放假去哪", travel.parse_travel("放假去哪旅游"))
    check("travel neg 放首歌", not travel.parse_travel("放首歌"))
    check("travel neg weather", not travel.parse_travel("明天天气怎么样"))
    check("travel neg 你去哪玩", not travel.parse_travel("你去哪玩"))
    check("travel neg 我在哪", not travel.parse_travel("我在哪"))

    check("prefs sea", "sea" in travel.parse_prefs("我想去看海"))
    check("prefs mountain", "mountain" in travel.parse_prefs("想去爬山"))
    check("prefs food", "food" in travel.parse_prefs("想找点美食"))
    check("area 唐山", travel.area_of("唐山") == "京津冀")
    check("area 唐山市", travel.area_of("唐山市") == "京津冀")
    check("area 保定", travel.area_of("保定") == "京津冀")
    check("area 上海", travel.area_of("上海") == "华东")
    check("area unknown", travel.area_of("某某城") == "")

    r = travel.recommend("唐山", month=12, text="我想去旅游", rng=random.Random(1))
    names = [s["name"] for s in r["spots"]]
    check("recommend winter 唐山 area", r["area"] == "京津冀" and len(names) == 2, r)
    check("recommend winter excludes summer-only", not any(n in ("秦皇岛北戴河", "承德避暑山庄") for n in names), names)
    check("recommend reply mentions origin", "唐山" in r["reply"] and "12月" in r["reply"], r["reply"])

    r = travel.recommend("唐山", month=12, text="我想去滑雪", rng=random.Random(1))
    check("recommend snow picks 崇礼", r["spots"][0]["name"] == "张家口崇礼", r["spots"])
    check("recommend snow prefs", "snow" in r["prefs"])

    r = travel.recommend("唐山", month=7, text="想去爬山", rng=random.Random(2))
    check("recommend summer mountain", "mountain" in r["spots"][0]["tags"],
          [(s["name"], s["tags"]) for s in r["spots"]])

    r = travel.recommend("广州", month=12, text="想去看海", rng=random.Random(3))
    check("recommend 广州 winter sea", r["area"] == "华南" and "sea" in r["spots"][0]["tags"],
          [(s["name"], s["tags"]) for s in r["spots"]])

    r = travel.recommend("某某城", month=5, text="我想去旅游", rng=random.Random(4))
    check("recommend unknown fallback", len(r["spots"]) == 2 and "某某城" in r["reply"], r["reply"])
    check("recommend reply length", len(r["reply"]) <= 90, (len(r["reply"]), r["reply"]))


def test_brain_helpers():
    check("clean_city 地区", brain._clean_city("保定地区") == "保定", brain._clean_city("保定地区"))
    check("clean_city 这边", brain._clean_city("唐山这边") == "唐山", brain._clean_city("唐山这边"))
    check("soft switch 我在保定", brain._city_switch_intent("我现在在保定") == (False, "保定"))
    check("soft switch 我在哪 blocked", brain._city_switch_intent("我在哪") is None)
    check("soft switch 我在哪个地区 blocked", brain._city_switch_intent("我在哪个地区") is None)
    check("echo marks 常用时间", "常用时间" in brain._ASR_ECHO_MARKS)
    check("echo marks 常用出行", "常用出行" in brain._ASR_ECHO_MARKS)
    check("prompt sync", "常用时间：今天几号" in brain.ASR_PROMPT and "常用出行：我想去旅游" in brain.ASR_PROMPT)


if __name__ == "__main__":
    test_clock()
    test_travel()
    test_brain_helpers()
    print("\n%d failed" % len(FAIL))
    if FAIL:
        print("FAILED:", FAIL)
        sys.exit(1)
    print("ALL PASSED")
