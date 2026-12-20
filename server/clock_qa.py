# -*- coding: utf-8 -*-
"""Hard-rule date / time / weekday / month-calendar Q&A (no LLM, no network)."""
import calendar
import datetime as _dt
import re

WEEKDAYS = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")
WEEK_SHORT = ("一", "二", "三", "四", "五", "六", "日")

_TIME_BLOCK = ("几点睡", "几点起", "几点吃", "几点出发", "几点走", "几点到", "几点回来", "几点下课",
               "几点下班", "几点上班", "几点上课", "几点开会", "几点开始", "几点结束", "几点开门",
               "几点关门", "几点有空", "几点能", "你几点", "他几点", "她几点", "现在几点睡")
_DATE_KEYS = ("今天几号", "今天几月几号", "今天多少号", "今天几号了", "今天几日", "今天日期",
              "今天是什么日子", "今天星期几", "今天周几", "今天礼拜几", "今天星期几了",
              "今日几号", "今日日期", "几月几号", "今天农历几号" if False else "今天是几月几号",
              "今天几月几日", "今天星期几呀", "今天周几了", "今天礼拜几了")
_TIME_EXACT = ("几点", "几点了", "几点钟", "几点钟了", "几时了", "现在几点", "现在几点了",
               "现在几点钟", "现在什么时间", "现在什么时间了", "现在时间", "现在的时间",
               "当前时间", "报时", "现在几时", "几点了呀")
_PUNCT_RE = re.compile(r"[\s，。！？!?、,.]+")


def _compact(text):
    return _PUNCT_RE.sub("", text or "")


def parse(text):
    """Return 'time' | 'date' | 'month' | 'year' | 'calendar' | None."""
    c = _compact(text)
    if not c:
        return None
    if any(k in c for k in _TIME_BLOCK):
        return None
    if any(k in c for k in ("日历", "月历")) and any(
            k in c for k in ("这个月", "本月", "当月", "今天", "现在", "看看", "查", "看", "月历", "日历")):
        if any(k in c for k in ("这个月", "本月", "当月", "月历")) or c in ("日历", "看看日历", "查日历", "看日历"):
            return "calendar"
    if any(k in c for k in _DATE_KEYS) or c in ("今天星期几", "今天周几", "今天礼拜几"):
        return "date"
    if any(k in c for k in ("现在几月", "今天几月", "这个月几月", "现在是几月", "现在几月份")):
        return "month"
    if any(k in c for k in ("今年是哪一年", "今年哪一年", "今年几几年", "今年是什么年",
                            "现在是哪一年", "现在哪一年", "现在是几几年", "今年是哪年")):
        return "year"
    if "报时" in c or c in _TIME_EXACT:
        return "time"
    if any(k in c for k in ("现在几点", "现在什么时间", "现在的时间", "当前时间", "现在时间")) or \
            c.endswith(("几点了", "几点钟了", "什么时间了", "几点了呀")):
        return "time"
    return None


def _period(h):
    if h < 5:
        return "凌晨"
    if h < 8:
        return "早上"
    if h < 12:
        return "上午"
    if h == 12:
        return "中午"
    if h < 18:
        return "下午"
    return "晚上"


def time_reply(now=None):
    now = now or _dt.datetime.now()
    h, m = now.hour, now.minute
    h12 = h % 12 or 12
    period = _period(h)
    if m == 0:
        return "现在是%s%d点整。" % (period, h12)
    return "现在是%s%d点%02d分。" % (period, h12, m)


def date_reply(now=None):
    now = now or _dt.datetime.now()
    d = now.date()
    return "今天是%d年%d月%d日，%s。" % (d.year, d.month, d.day, WEEKDAYS[d.weekday()])


def month_reply(now=None):
    now = now or _dt.datetime.now()
    d = now.date()
    return "现在是%d年%d月，今天是%d日，%s。" % (d.year, d.month, d.day, WEEKDAYS[d.weekday()])


def year_reply(now=None):
    now = now or _dt.datetime.now()
    return "今年是%d年。" % now.year


def month_grid(year, month):
    """Return weeks (Monday first) with 0 for padding cells."""
    first_wd, days = calendar.monthrange(year, month)
    cells = [0] * first_wd + list(range(1, days + 1))
    while len(cells) % 7:
        cells.append(0)
    return [cells[i:i + 7] for i in range(0, len(cells), 7)]


def calendar_reply(now=None):
    now = now or _dt.datetime.now()
    d = now.date()
    days = calendar.monthrange(d.year, d.month)[1]
    left = days - d.day
    tail = "今天就是这个月的最后一天啦。" if left == 0 else "这个月还剩%d天。" % left
    return "%d年%d月%d日，%s，本月共%d天，%s" % (
        d.year, d.month, d.day, WEEKDAYS[d.weekday()], days, tail)


def answer(text, now=None):
    """Return (intent, reply, data) or None when not a date/time question."""
    intent = parse(text)
    if not intent:
        return None
    now = now or _dt.datetime.now()
    d = now.date()
    data = {"intent": intent, "date": d.isoformat(), "weekday": WEEKDAYS[d.weekday()],
            "time": now.strftime("%H:%M")}
    if intent == "time":
        return intent, time_reply(now), data
    if intent == "date":
        return intent, date_reply(now), data
    if intent == "month":
        return intent, month_reply(now), data
    if intent == "year":
        return intent, year_reply(now), data
    data["calendar"] = {"year": d.year, "month": d.month, "weekdays": list(WEEK_SHORT),
                        "weeks": month_grid(d.year, d.month), "today": d.day}
    return intent, calendar_reply(now), data
