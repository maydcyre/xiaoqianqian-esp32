# -*- coding: utf-8 -*-
"""Voice bookkeeping for 小千千 (千问大小姐): parse expenses from spoken text,
store them in ledger.json, and produce tsundere ledger comments.
"""
import json
import math
import os
import random
import re
import threading
import time
from pathlib import Path

_DATA_DIR = Path(os.environ.get("QIANQIAN_DATA_DIR") or Path(__file__).resolve().parent)
_DATA_DIR.mkdir(parents=True, exist_ok=True)
DATA = _DATA_DIR / "ledger.json"
_lock = threading.Lock()

CATEGORY_KEYWORDS = [
    ("饮品", ["奶茶", "咖啡", "拿铁", "美式", "饮料", "果汁", "可乐", "雪碧", "茶", "水", "酒", "啤酒",
              "奶茶店", "星巴克", "瑞幸", "喜茶", "蜜雪"]),
    ("餐饮", ["早饭", "早餐", "午饭", "午餐", "晚饭", "晚餐", "夜宵", "宵夜", "外卖", "吃饭", "饭", "面",
              "粉", "火锅", "烧烤", "零食", "小吃", "快餐", "食堂", "水果", "蛋糕", "面包", "汉堡",
              "披萨", "寿司", "便当", "餐"]),
    ("交通", ["打车", "滴滴", "出租车", "地铁", "公交", "高铁", "火车", "飞机", "机票", "车票", "加油",
              "油费", "停车", "过路费", "骑车", "共享单车", "交通"]),
    ("购物", ["衣服", "裤子", "裙子", "鞋", "包包", "化妆品", "护肤", "口红", "数码", "手机", "电脑",
              "键盘", "耳机", "书", "文具", "日用品", "超市", "淘宝", "京东", "拼多多", "购物"]),
    ("娱乐", ["电影", "游戏", "氪金", "唱歌", "ktv", "旅游", "门票", "展览", "演出", "剧本杀", "健身",
              "运动", "娱乐"]),
    ("居家", ["房租", "水电", "电费", "水费", "燃气", "物业", "网费", "话费", "流量", "宽带", "家具",
              "家电", "居家"]),
]

LEDGER_LINES = {
    "餐饮": [
        "又吃了{item}，花了{amount}元……今天已经吃掉{total}元了，哼。",
        "{item}{amount}元？本小姐倒要看看好不好吃。今日餐饮共{total}元。",
        "记下了，{item}{amount}元。今天累计花了{total}元，胃和钱包都要注意啊。",
    ],
    "饮品": [
        "{item}{amount}元……你今天喝掉的钱加起来有{total}元了，少喝点啦。",
        "哼，又是{item}。今日合计{total}元，本小姐可都记着呢。",
        "{item}，{amount}元，记下。今天一共花{total}元，糖分超标警告。",
    ],
    "交通": [
        "{item}{amount}元，出行开销记上了。今天累计{total}元。",
        "哼，又到处乱跑，{item}花了{amount}元，今日共{total}元。",
        "{item}{amount}元已记录。今天交通费加其他一共{total}元了。",
    ],
    "购物": [
        "{item}就要{amount}元？今天已经花掉{total}元了，手别太松。",
        "记下了：{item}{amount}元。哼，你今天累计消费{total}元。",
        "{item}{amount}元……本小姐先记着。今日合计{total}元，看清楚了吗？",
    ],
    "娱乐": [
        "玩{item}花了{amount}元，今天一共{total}元，开心归开心，钱包在哭哦。",
        "{item}{amount}元，记下。今日娱乐加其他共{total}元。",
        "哼，还有心思{item}。{amount}元记好了，今天累计{total}元。",
    ],
    "居家": [
        "{item}{amount}元，家用开销本小姐也帮你记着。今日合计{total}元。",
        "记下{item}{amount}元。今天一共花了{total}元。",
        "{item}花{amount}元……会过日子是好事，但今天已经{total}元了。",
    ],
    "其他": [
        "{item}{amount}元，记下了。今天累计{total}元。",
        "哼，「{item}」也算开销？{amount}元记账完毕，今日共{total}元。",
        "{item}，{amount}元。今日合计{total}元，你自己心里有数就好。",
    ],
}

LEDGER_BIG_LINES = [
    "{amount}元！你疯了吗！",
    "这一笔就{amount}元……本小姐需要冷静一下。",
    "{amount}元可不是小数目，想清楚了吗？",
]

LEDGER_PARSE_FAIL = [
    "本小姐没看懂……写成「奶茶 18」这样嘛。",
    "哼，连金额都不写，本小姐怎么记账？",
    "至少要告诉本小姐花了多少钱呀。",
]

LEDGER_EMPTY = "今天还没有记账，你是忘记花钱了吗？"

QUERY_LINES = [
    "哼，今天已经花了{total}元，共{count}笔。本月累计{month}元。",
    "今天花了{total}元，记了{count}笔账呢。这个月一共花掉{month}元了。",
    "{count}笔账，今天合计{total}元。本月累计{month}元，自己心里有数吧。",
]

BIG_THRESHOLD = 200

_FW = str.maketrans("０１２３４５６７８９．", "0123456789.")
_UNIT_RE = re.compile(r"(块钱|块|元|人民币|软妹币|大洋|毛|角|分|rmb|钱)", re.I)
_SPEND_RE = re.compile(r"(花掉|花了|花费|用掉|用了|消费|支出|付了|共计|合计|一共|大约|大概|差不多|接近|刚好|正好)")
_DAY_RE = re.compile(r"(今天|昨天|刚才|刚刚|上午|下午|晚上|中午|早上)")
_RECORD_RE = re.compile(r"(帮我记一笔|帮我记账|帮我记一下|帮我记|记一笔|记个账|记账|记一下|记下来|记上|记个|记下)")
_LEAD_RE = re.compile(r"^(?:买了|买|吃了|吃|喝了|喝|来了|来|要了|要)")


# ---------------------------------------------------------------- Chinese numerals
_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNITS = {"十": 10, "百": 100, "千": 1000}
_CN_CHARS = "零一二两三四五六七八九十百千万"
_CN_MONEY_RE = re.compile(r"([%s]+)(?=[块元钱])" % _CN_CHARS)
_CN_TAIL_RE = re.compile(r"^(.{1,12}?)([%s]+)$" % _CN_CHARS)
_CN_BAD_ITEMS = {"买了", "买", "要", "吃", "喝", "来", "花", "花了", "用了", "一共", "总共",
                 "大概", "大约", "差不多", "今天", "昨天", "刚才", "还剩", "剩"}


def _cn_to_num(s):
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
        elif ch == "万":
            section = (section + number) * 10000
            total += section
            section = 0
            number = 0
        else:
            return None
    return total + section + number


def normalize_numbers(text):
    """Turn spoken Chinese numerals into digits when they are clearly an amount."""
    s = str(text or "").translate(_FW)
    if re.search(r"\d", s):
        return s

    def repl(m):
        n = _cn_to_num(m.group(1))
        return str(n) if n and n > 0 else m.group(0)

    s2 = _CN_MONEY_RE.sub(repl, s)
    if re.search(r"\d", s2):
        return s2
    m = _CN_TAIL_RE.match(s2.strip())
    if m:
        item, num = m.group(1).strip(), m.group(2)
        if item not in _CN_BAD_ITEMS and len(item) >= 2:
            n = _cn_to_num(num)
            if n and n > 0:
                return item + str(n)
    return s


# ---------------------------------------------------------------- parsing / categories
def categorize(item):
    s = str(item or "").lower()
    if not s:
        return "其他"
    best_cat, best_len = "其他", 0
    for cat, words in CATEGORY_KEYWORDS:
        for w in words:
            if len(w) > best_len and w.lower() in s:
                best_cat, best_len = cat, len(w)
    return best_cat


def fmt_money(n):
    try:
        v = float(n)
    except (TypeError, ValueError):
        return "0"
    if not math.isfinite(v):
        return "0"
    if v == int(v):
        return str(int(v))
    return str(round(v, 2))


def parse_expense(text):
    raw = normalize_numbers(text).strip()
    if not raw:
        return {"ok": False, "reason": "empty"}
    m = re.search(r"\d+(?:\.\d+)?", raw)
    if not m:
        return {"ok": False, "reason": "no-amount"}
    amount = round(float(m.group(0)) * 100) / 100
    if not amount > 0:
        return {"ok": False, "reason": "bad-amount"}
    if amount > 10000000:
        return {"ok": False, "reason": "amount-too-large"}
    item = raw[:m.start()] + " " + raw[m.end():]
    item = re.sub(r"\d+(?:\.\d+)?", " ", item)
    item = re.sub(r"[￥¥$€£]", " ", item)
    item = _UNIT_RE.sub(" ", item)
    item = _SPEND_RE.sub(" ", item)
    item = _DAY_RE.sub(" ", item)
    item = _RECORD_RE.sub(" ", item)
    item = re.sub(r"[:：,，。.!！?？、;；\-\s]+", " ", item).strip()
    item = _LEAD_RE.sub("", item).strip()
    if not item:
        item = "未命名开销"
    if len(item) > 24:
        item = item[:24]
    return {"ok": True, "item": item, "category": categorize(item), "amount": amount}


def fill(tpl, vars_):
    return re.sub(r"\{(\w+)\}", lambda m: str(vars_.get(m.group(1), m.group(0))), str(tpl))


def ledger_comment(item, amount, category, total_today):
    pool = LEDGER_LINES.get(category) or LEDGER_LINES["其他"]
    text = fill(random.choice(pool), {"item": item, "amount": fmt_money(amount),
                                      "total": fmt_money(total_today)})
    if amount >= BIG_THRESHOLD:
        text += " " + fill(random.choice(LEDGER_BIG_LINES), {"amount": fmt_money(amount)})
    return text


def query_comment(total_today, count, month_total):
    return fill(random.choice(QUERY_LINES), {"total": fmt_money(total_today), "count": count,
                                             "month": fmt_money(month_total)})


# ---------------------------------------------------------------- storage
def _load():
    try:
        obj = json.loads(DATA.read_text(encoding="utf-8"))
        entries = obj.get("entries") if isinstance(obj, dict) else obj
        return [e for e in (entries or []) if isinstance(e, dict)]
    except Exception:
        return []


def _save(entries):
    data = json.dumps({"entries": entries}, ensure_ascii=False, indent=1)
    tmp = DATA.with_name(DATA.name + ".tmp")
    try:
        tmp.write_text(data, encoding="utf-8")
        tmp.replace(DATA)
    except OSError:
        # Windows: AV/indexer holding the target open makes os.replace fail with
        # PermissionError; fall back to an in-place overwrite.
        DATA.write_text(data, encoding="utf-8")
        try:
            tmp.unlink()
        except OSError:
            pass


def add_entry(item, category, amount, src="voice"):
    now = time.time()
    entry = {"ts": round(now, 3), "date": time.strftime("%Y-%m-%d", time.localtime(now)),
             "item": item, "category": category, "amount": round(float(amount), 2), "src": src}
    with _lock:
        entries = _load()
        entries.append(entry)
        _save(entries)
        total = round(sum(float(e.get("amount", 0)) for e in entries
                          if e.get("date") == entry["date"]), 2)
    return entry, total


def summary():
    now = time.time()
    today = time.strftime("%Y-%m-%d", time.localtime(now))
    month = time.strftime("%Y-%m", time.localtime(now))
    with _lock:
        entries = _load()
    todays = [e for e in entries if e.get("date") == today]
    months = [e for e in entries if str(e.get("date", "")).startswith(month)]
    cats = {}
    for e in months:
        c = str(e.get("category") or "其他")
        cats[c] = round(cats.get(c, 0) + float(e.get("amount", 0)), 2)
    return {"today": today,
            "today_total": round(sum(float(e.get("amount", 0)) for e in todays), 2),
            "today_count": len(todays),
            "month_total": round(sum(float(e.get("amount", 0)) for e in months), 2),
            "month_count": len(months),
            "categories": [{"name": k, "amount": v}
                           for k, v in sorted(cats.items(), key=lambda kv: -kv[1])],
            "entries": entries[::-1],
            "recent": entries[-10:][::-1]}


def delete_entry(ts):
    try:
        target = float(ts)
    except (TypeError, ValueError):
        return False
    with _lock:
        entries = _load()
        keep = []
        removed = False
        for e in entries:
            try:
                same = abs(float(e.get("ts", -1)) - target) < 1e-6
            except (TypeError, ValueError):
                same = False
            if same and not removed:
                removed = True
                continue
            keep.append(e)
        if not removed:
            return False
        _save(keep)
        return True
