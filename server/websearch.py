# -*- coding: utf-8 -*-
"""D4 web search + real-time stock quotes (keyless sources, in-memory cache)."""
import html
import re
import threading
import time
import xml.etree.ElementTree as ET
from urllib.parse import quote_plus, urlsplit

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
BING_RSS = (
    "https://cn.bing.com/search?format=rss&q=%s",
    "https://www.bing.com/search?format=rss&q=%s",
)
STOCK_SUGGEST = "https://smartbox.gtimg.cn/s3/?q=%s&t=all"
STOCK_QUOTE = "https://qt.gtimg.cn/q=%s"

WEB_TTL = 600
EMPTY_TTL = 60
STOCK_TTL = 20
_CACHE_MAX = 128
_cache = {}
_cache_lock = threading.Lock()

_PUNCT_RE = re.compile(r"[\s，。！？!?、,.…~～\"'“”‘’]+")
_TAG_RE = re.compile(r"<[^>]+>")
_URL_RE = re.compile(r"https?://\S+")
_UNI_RE = re.compile(r"\\u([0-9a-fA-F]{4})")

_EXPLICIT_RE = re.compile(
    r"^(?:小千千[，,、\s]*)?(?:请|麻烦)?(?:你)?(?:帮我|给我|替我|我想|我要)?"
    r"(?:上网|网上|联网|在线)?"
    r"(?:搜一下|搜一搜|搜搜|搜索一下|搜索|查一下|查一查|查查|查询一下|查询|百度一下|谷歌一下|找一下|找找)"
    r"(?:一下|呗|吧|呀|嘛)?")
_SEARCH_BLOCK = ("提醒", "闹钟", "账本", "记账", "花了多少", "今天花", "你记得", "记忆", "忘掉",
                 "天气", "下雨", "带伞", "几号", "星期几", "几点", "日历", "城市", "地区", "旅游",
                 "去哪玩", "放歌", "放首歌", "下一首", "开灯", "关灯", "睡觉", "醒醒", "音量",
                 "大声点", "小声点", "番茄钟", "生日")
_NEWS_WORDS = ("新闻", "热搜", "头条", "要闻", "新鲜事")
_NEWS_CUES = ("有什么", "有哪些", "发生什么", "发生了什么", "报一下", "说说", "讲讲", "来点",
              "看看", "查", "搜", "今天新闻", "今日新闻", "最近新闻", "最新新闻", "今日要闻",
              "时事新闻", "热搜", "头条", "新鲜事", "最近发生", "今天发生")
_STOCK_KEYS = ("股价", "股票", "大盘", "上证指数", "深证成指", "深成指", "创业板指", "沪深300",
               "恒生指数", "恒指", "纳斯达克", "纳指", "道琼斯", "道指", "标普500", "行情",
               "涨停", "跌停", "收盘", "涨了", "跌了")
_REALTIME_KEYS = ("最新消息", "最新进展", "最新情况", "比特币价格", "比特币多少钱", "金价",
                  "黄金价格", "油价", "汇率", "比分", "比赛结果", "谁赢了")
_REALTIME_CUES = ("多少", "怎么样", "吗", "呢", "了没", "最新", "最近", "今天", "现在", "查", "报")
_STOCK_STOP = ("帮我", "给我", "查一下", "查一查", "查查", "查询", "搜索一下", "搜索", "搜一下",
               "搜一搜", "搜搜", "百度一下", "小千千", "今天", "现在", "最新", "实时", "报一下",
               "看看", "请问", "一下", "股价", "股票", "行情", "价格", "多少钱", "怎么样", "多少",
               "涨了", "跌了", "收盘", "大盘", "股市", "a股", "A股", "指数", "的", "了", "吗", "呢",
               "呀", "啊", "？", "?")
_Q_LEAD = ("请问", "麻烦", "你知道", "告诉我", "我想知道", "我想问", "介绍一下", "介绍下",
           "什么是", "什么叫", "谁是")
_Q_TAIL = ("是什么意思", "什么意思", "怎么样", "怎么回事", "是多少", "多少钱", "是谁", "是什么",
           "是啥", "为什么", "有哪些", "有什么", "在哪里", "在哪", "多少", "吗", "呢", "啊", "呀", "吧", "了")
_NEWS_FILLER = set("今天今日最近最新现在目前有什么哪些发生啥都报一下说说讲讲来点看看查搜新鲜事新闻热搜头条要闻榜单热点")

INDEX_ALIASES = (
    ("上证指数", "sh000001"), ("上证综指", "sh000001"), ("深证成指", "sz399001"),
    ("深成指", "sz399001"), ("创业板指", "sz399006"), ("创业板", "sz399006"),
    ("沪深300", "sh000300"), ("恒生指数", "hkHSI"), ("恒指", "hkHSI"),
    ("纳斯达克", "usIXIC"), ("纳指", "usIXIC"), ("道琼斯", "usDJI"),
    ("道指", "usDJI"), ("标普500", "usINX"), ("标普", "usINX"), ("科创50", "sh000688"),
)
MAIN_INDEXES = (("sh000001", "上证指数"), ("sz399001", "深证成指"), ("sz399006", "创业板指"))
MARKET_UNIT = {"sh": "元", "sz": "元", "hk": "港元", "us": "美元"}
_TYPE_RANK = {"GP-A": 0, "GP": 1, "ZS": 2}


def _cache_get(key):
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if not hit:
            return None
        exp, val = hit
        if exp < now:
            _cache.pop(key, None)
            return None
        return val


def _cache_set(key, val, ttl):
    now = time.time()
    with _cache_lock:
        if len(_cache) >= _CACHE_MAX and key not in _cache:
            for k in sorted(_cache, key=lambda x: _cache[x][0])[: max(1, _CACHE_MAX // 4)]:
                _cache.pop(k, None)
        _cache[key] = (now + ttl, val)


def clear_cache():
    with _cache_lock:
        _cache.clear()


def _news_query(c):
    if "热搜" in c or "头条" in c or "热榜" in c:
        return "今日热榜"
    if "最近" in c or "最新" in c:
        return "最近新闻"
    return "今天新闻"


def _normalize_web_query(text):
    s = (text or "").strip()
    changed = True
    while changed:
        changed = False
        for w in _Q_LEAD:
            if s.startswith(w) and len(s) > len(w) + 1:
                s = s[len(w):].strip()
                changed = True
                break
        for w in sorted(_Q_TAIL, key=len, reverse=True):
            if s.endswith(w) and len(s) > len(w) + 1:
                s = s[:-len(w)].strip()
                changed = True
                break
    s = re.sub(r"\s+", " ", s).strip(" ，。！？!?、,.…~～")
    return s or (text or "").strip()


def parse_query(text):
    """Return {"type": "web"|"stock", "query": ...} when D4 should handle the text."""
    raw = (text or "").strip()
    if not raw:
        return None
    m = _EXPLICIT_RE.match(raw)
    if m:
        q = raw[m.end():].strip(" ，。！？!?、,.…~～")
        if not q:
            return None
        if any(k in q for k in _SEARCH_BLOCK):
            return None
        if any(w in q for w in _NEWS_WORDS) and all(ch in _NEWS_FILLER for ch in _PUNCT_RE.sub("", q)):
            return {"type": "web", "query": _news_query(_PUNCT_RE.sub("", q)), "explicit": True}
        if any(k in q for k in _STOCK_KEYS):
            return {"type": "stock", "query": q, "explicit": True}
        return {"type": "web", "query": _normalize_web_query(q), "explicit": True}
    c = _PUNCT_RE.sub("", raw)
    if not c:
        return None
    if any(w in c for w in _NEWS_WORDS) and any(k in c for k in _NEWS_CUES):
        return {"type": "web", "query": _news_query(c), "explicit": False}
    if any(k in c for k in _STOCK_KEYS):
        return {"type": "stock", "query": raw, "explicit": False}
    if any(k in c for k in _REALTIME_KEYS) and (
            any(k in c for k in _REALTIME_CUES)
            or any(k in c for k in ("金价", "油价", "汇率", "比特币价格", "最新消息", "最新进展", "最新情况"))):
        q = _normalize_web_query(_strip_cmd(raw))
        if q and not any(k in q for k in _SEARCH_BLOCK):
            return {"type": "web", "query": q, "explicit": False}
    return None


def _strip_cmd(text):
    m = _EXPLICIT_RE.match(text or "")
    s = (text or "")[m.end():] if m else (text or "")
    return s.strip(" ，。！？!?、,.…~～")


def _clean_text(s):
    s = _TAG_RE.sub(" ", s or "")
    s = html.unescape(s)
    s = _URL_RE.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def parse_rss(xml_text, limit=5):
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    out = []
    seen = set()
    for item in root.findall(".//item"):
        title = _clean_text(item.findtext("title"))
        snippet = _clean_text(item.findtext("description"))
        link = (item.findtext("link") or "").strip()
        if not title or title in seen:
            continue
        seen.add(title)
        try:
            source = urlsplit(link).netloc
        except Exception:
            source = ""
        out.append({"title": title[:120], "snippet": snippet[:240],
                    "url": link, "source": source})
        if len(out) >= limit:
            break
    return out


def _http_get(url, timeout=8, headers=None):
    h = {"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"}
    if headers:
        h.update(headers)
    return requests.get(url, timeout=timeout, headers=h)


def _fetch_bing(query, limit=5):
    q = quote_plus(query)
    last_err = None
    for base in BING_RSS:
        try:
            r = _http_get(base % q)
            r.raise_for_status()
            last_err = None
            items = parse_rss(r.text, limit=limit)
            if items:
                return items
        except Exception as e:
            last_err = e
    if last_err:
        raise RuntimeError("bing fail: %r" % (last_err,))
    return []


def search(query, limit=5):
    """Return (results, cached). Results: [{title, snippet, url, source}]."""
    key = ("web", re.sub(r"\s+", " ", (query or "").strip()).lower())
    hit = _cache_get(key)
    if hit is not None:
        return hit, True
    items = _fetch_bing(query, limit=limit)
    _cache_set(key, items, WEB_TTL if items else EMPTY_TTL)
    return items, False


def _unescape_hint(s):
    return _UNI_RE.sub(lambda m: chr(int(m.group(1), 16)), s)


def _suggest_candidates(name):
    key = ("sug", name)
    hit = _cache_get(key)
    if hit is not None:
        return hit
    r = _http_get(STOCK_SUGGEST % quote_plus(name), timeout=6)
    r.raise_for_status()
    m = re.search(r'v_hint="([^"]*)"', r.text or "")
    raw = _unescape_hint(m.group(1)) if m else ""
    cands = []
    if raw and raw != "N":
        for ent in raw.split("^"):
            parts = ent.split("~")
            if len(parts) >= 5 and parts[0] and parts[1]:
                cands.append({"market": parts[0], "code": parts[1],
                              "name": parts[2], "type": parts[4]})
    _cache_set(key, cands, WEB_TTL)
    return cands


def _pick_candidate(cands, name):
    for c in cands:
        if c["name"] == name:
            return c
    if not cands:
        return None
    ranked = sorted(enumerate(cands), key=lambda ic: (_TYPE_RANK.get(ic[1]["type"], 3), ic[0]))
    return ranked[0][1]


def _quote_code(c):
    mkt = c["market"].lower()
    code = c["code"]
    if mkt == "us":
        code = code.split(".")[0].upper()
    return mkt + code


def parse_quote_body(raw):
    if isinstance(raw, (bytes, bytearray)):
        text = raw.decode("gbk", "ignore")
    else:
        text = raw or ""
    m = re.search(r'v_([A-Za-z0-9_.]+)="([^"]*)"', text)
    if not m:
        return None
    parts = m.group(2).split("~")
    if len(parts) < 35:
        return None
    try:
        price = float(parts[3])
        prev = float(parts[4])
        change = float(parts[31])
        pct = float(parts[32])
    except (ValueError, IndexError):
        return None
    market = m.group(1)[:2].lower()
    code = parts[2]
    if market == "us":
        code = code.split(".")[0].upper()
    return {"code": code, "name": re.sub(r"^(?:XD|XR|DR)", "", parts[1]),
            "price": price, "prev": prev, "change": change, "pct": pct,
            "time": parts[30], "market": market}


def _quote_one(code, name_hint=""):
    key = ("quote", code)
    hit = _cache_get(key)
    if hit is not None:
        q = dict(hit) if hit else None
    else:
        try:
            r = _http_get(STOCK_QUOTE % code, timeout=6)
            r.raise_for_status()
            q = parse_quote_body(r.content)
        except Exception as e:
            print("[search] quote fail %s: %r" % (code, e), flush=True)
            q = None
        _cache_set(key, q, STOCK_TTL)
        q = dict(q) if q else None
    if q:
        q["display_name"] = name_hint or q.get("name") or q.get("code")
    return q


def _stock_target(text):
    raw = (text or "").strip()
    m = _EXPLICIT_RE.match(raw)
    if m:
        raw = raw[m.end():]
    s = _PUNCT_RE.sub(" ", raw)
    for w in sorted(_STOCK_STOP, key=len, reverse=True):
        s = s.replace(w, " ")
    return re.sub(r"\s+", "", s)


def stock_info(text):
    """Return {"mode": "stock"|"index", "query", "quotes": [...]} or None."""
    raw = (text or "").strip()
    c = _PUNCT_RE.sub("", raw)
    specific = []
    for alias, code in INDEX_ALIASES:
        if alias in c and code not in specific:
            specific.append(code)
    if specific:
        quotes = []
        for code in specific[:2]:
            q = _quote_one(code)
            if q:
                q["unit"] = "点"
                quotes.append(q)
        if quotes:
            return {"mode": "index", "query": raw, "quotes": quotes}
    if (any(k in c for k in ("大盘", "股市", "a股", "A股", "指数", "行情"))
            and not any(k in c for k in ("股价", "股票"))):
        quotes = []
        for code, nm in MAIN_INDEXES:
            q = _quote_one(code, nm)
            if q:
                q["unit"] = "点"
                quotes.append(q)
        if quotes:
            return {"mode": "index", "query": raw, "quotes": quotes}
    target = _stock_target(raw)
    if len(target) < 2:
        return None
    try:
        cands = _suggest_candidates(target)
    except Exception as e:
        print("[search] suggest fail: %r" % (e,), flush=True)
        cands = []
    cand = _pick_candidate(cands, target)
    if not cand:
        return None
    q = _quote_one(_quote_code(cand), cand["name"])
    if not q:
        return None
    q["unit"] = MARKET_UNIT.get(cand["market"], "元")
    return {"mode": "stock", "query": raw, "quotes": [q]}


def _fmt_num(v):
    if abs(v) >= 100:
        return "%.2f" % v
    if abs(v) >= 1:
        return ("%.2f" % v).rstrip("0").rstrip(".")
    return ("%.4f" % v).rstrip("0").rstrip(".")


def format_stock(info):
    parts = []
    index_mode = info.get("mode") == "index"
    for q in info.get("quotes") or []:
        name = q.get("display_name") or q.get("name") or ""
        head = name if index_mode else "%s（%s）" % (name, q.get("code") or "")
        unit = q.get("unit") or "元"
        pct = q.get("pct") or 0.0
        chg = q.get("change") or 0.0
        if pct > 0.0001:
            move = "涨%.2f%%，涨了%s%s" % (pct, _fmt_num(abs(chg)), unit)
        elif pct < -0.0001:
            move = "跌%.2f%%，跌了%s%s" % (abs(pct), _fmt_num(abs(chg)), unit)
        else:
            move = "平盘"
        parts.append("%s报%s%s，%s" % (head, _fmt_num(q.get("price") or 0), unit, move))
    return "；".join(parts) + "。"


REALTIME_TTL = 30
GOLD_URL = "https://qt.gtimg.cn/q=hf_XAU"
FX_URL = "https://hq.sinajs.cn/list=fx_susdcny"
FX_HEADERS = {"Referer": "https://finance.sina.com.cn"}


def _quote_gold():
    key = ("gold",)
    hit = _cache_get(key)
    if hit is not None:
        return dict(hit) if hit else None
    q = None
    try:
        text = _http_get(GOLD_URL, timeout=6).content.decode("gbk", "ignore")
        m = re.search(r'v_hf_XAU="([^"]*)"', text)
        parts = m.group(1).split(",") if m else []
        if len(parts) >= 8:
            price = float(parts[0])
            pct = float(parts[1])
            prev = float(parts[7])
            q = {"price": price, "pct": pct, "change": price - prev,
                 "time": parts[6], "date": parts[12] if len(parts) > 12 else ""}
    except Exception as e:
        print("[search] gold quote fail: %r" % (e,), flush=True)
    _cache_set(key, q, REALTIME_TTL)
    return dict(q) if q else None


def _quote_usdcny():
    key = ("fx_usdcny",)
    hit = _cache_get(key)
    if hit is not None:
        return dict(hit) if hit else None
    q = None
    try:
        text = _http_get(FX_URL, timeout=6, headers=FX_HEADERS).content.decode("gbk", "ignore")
        m = re.search(r'hq_str_fx_susdcny="([^"]*)"', text)
        parts = m.group(1).split(",") if m else []
        if len(parts) >= 3:
            q = {"rate": float(parts[1]), "name": parts[9] if len(parts) > 9 and parts[9] else "在岸人民币",
                 "time": parts[0]}
    except Exception as e:
        print("[search] usdcny quote fail: %r" % (e,), flush=True)
    _cache_set(key, q, REALTIME_TTL)
    return dict(q) if q else None


def realtime_info(text):
    """Deterministic quotes for gold / USD-CNY; None lets the query fall through to web search."""
    c = _PUNCT_RE.sub("", text or "")
    if any(k in c for k in ("金价", "黄金价格", "黄金多少钱", "黄金多少")):
        g = _quote_gold()
        if not g:
            return None
        fx = _quote_usdcny() if any(k in c for k in ("多少", "人民币", "克", "国内", "现在", "今天", "今日")) else None
        return {"kind": "gold", "quote": g, "usdcny": (fx or {}).get("rate")}
    if "汇率" in c and any(k in c for k in ("美元", "美金", "人民币")):
        fx = _quote_usdcny()
        return {"kind": "fx", "quote": fx} if fx else None
    return None


def format_realtime(info):
    q = info.get("quote") or {}
    if info.get("kind") == "gold":
        pct = q.get("pct") or 0.0
        if pct > 0.0001:
            move = "涨%.2f%%" % pct
        elif pct < -0.0001:
            move = "跌%.2f%%" % abs(pct)
        else:
            move = "持平"
        reply = "国际现货黄金报%s美元/盎司，%s" % (_fmt_num(q.get("price") or 0), move)
        rate = info.get("usdcny")
        if rate:
            reply += "，按汇率折算约%.0f元人民币一克" % ((q.get("price") or 0) * rate / 31.1035)
        return reply + "。"
    if info.get("kind") == "fx":
        rate = ("%.4f" % (q.get("rate") or 0)).rstrip("0").rstrip(".")
        return "美元兑人民币报%s，%s。" % (rate, q.get("name") or "在岸人民币")
    return ""
