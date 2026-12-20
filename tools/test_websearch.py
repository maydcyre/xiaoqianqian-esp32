# -*- coding: utf-8 -*-
"""Unit tests for D4 web search + sleeping wake-word fixes (no network needed)."""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

import brain  # noqa: E402
import websearch  # noqa: E402

fails = []


def check(name, cond, detail=""):
    if cond:
        print("PASS", name, detail)
    else:
        fails.append(name)
        print("FAIL", name, detail)


# ---------------- parse_query ----------------
q = websearch.parse_query
check("news today", q("今天有什么新闻") == {"type": "web", "query": "今天新闻", "explicit": False})
check("news hot", q("最近有什么热搜") == {"type": "web", "query": "今日热榜", "explicit": False})
check("news recent", q("最近新闻") == {"type": "web", "query": "最近新闻", "explicit": False})
check("explicit web strips wrappers", q("帮我搜一下马斯克是谁") ==
      {"type": "web", "query": "马斯克", "explicit": True})
check("explicit news", q("小千千搜一下最近有什么新闻") ==
      {"type": "web", "query": "最近新闻", "explicit": True})
check("stock stock", q("贵州茅台股价") == {"type": "stock", "query": "贵州茅台股价", "explicit": False})
check("stock index", q("今天大盘怎么样") == {"type": "stock", "query": "今天大盘怎么样", "explicit": False})
check("explicit stock", q("帮我查一下腾讯股票") == {"type": "stock", "query": "腾讯股票", "explicit": True})
check("realtime gold", q("现在金价多少") == {"type": "web", "query": "现在金价", "explicit": False})
check("realtime bare fx", q("美元汇率") == {"type": "web", "query": "美元汇率", "explicit": False})
check("realtime bitcoin", q("今天比特币价格多少") ==
      {"type": "web", "query": "今天比特币价格", "explicit": False})
for blocked in ("提醒我吃药", "帮我查一下唐山天气", "查一下明天几号", "帮我搜一下怎么记账",
                "放首歌", "开灯", "先去睡觉", "你记得我什么", "今天天气怎么样", "随便聊聊"):
    check("not search: " + blocked, q(blocked) is None, repr(q(blocked)))

# ---------------- RSS + quote parsing ----------------
RSS = """<?xml version="1.0"?><rss><channel>
<item><title> 标题一 &amp; 测试 </title><description>摘要 &lt;b&gt;内容&lt;/b&gt; https://x.test/a </description>
<link>https://www.example.com/news/1</link></item>
<item><title>标题一 &amp; 测试</title><description>重复</description><link>https://dup</link></item>
<item><title>标题二</title><description>摘要二</description><link>https://news.example.org/2</link></item>
</channel></rss>"""
items = websearch.parse_rss(RSS, limit=5)
check("rss parses & cleans & dedupes", len(items) == 2 and items[0]["title"] == "标题一 & 测试"
      and items[0]["snippet"] == "摘要 内容" and items[0]["source"] == "www.example.com"
      and items[1]["source"] == "news.example.org", repr(items))
check("rss bad xml -> []", websearch.parse_rss("<rss><channel>", 5) == [])
check("rss limit", len(websearch.parse_rss(RSS, limit=1)) == 1)

parts = ["", "XD贵州茅", "600519", "1516.44", "1486.40"]
while len(parts) < 35:
    parts.append("0")
parts[30] = "20261218161453"
parts[31] = "30.04"
parts[32] = "2.02"
raw = ('v_sh600519="' + "~".join(parts) + '";').encode("gbk")
quote = websearch.parse_quote_body(raw)
check("quote parse", quote and quote["name"] == "贵州茅" and quote["code"] == "600519"
      and quote["price"] == 1516.44 and quote["pct"] == 2.02 and quote["market"] == "sh", repr(quote))
us_parts = list(parts)
us_parts[1] = "特斯拉"
us_parts[2] = "TSLA.OQ"
us_raw = ('v_usTSLA="' + "~".join(us_parts) + '";').encode("gbk")
uq = websearch.parse_quote_body(us_raw)
check("quote us code cleanup", uq and uq["code"] == "TSLA" and uq["market"] == "us", repr(uq))
check("quote bad -> None", websearch.parse_quote_body("garbage") is None)

check("quote code us strips suffix", websearch._quote_code({"market": "us", "code": "tsla.oq"}) == "usTSLA")
check("quote code hk", websearch._quote_code({"market": "hk", "code": "00700"}) == "hk00700")

fmt = websearch.format_stock({"mode": "stock", "quotes": [
    {"display_name": "贵州茅台", "code": "600519", "price": 1516.44, "pct": 2.02,
     "change": 30.04, "unit": "元"}]})
check("format stock up", fmt == "贵州茅台（600519）报1516.44元，涨2.02%，涨了30.04元。", fmt)
fmt = websearch.format_stock({"mode": "index", "quotes": [
    {"display_name": "上证指数", "code": "000001", "price": 3619.74, "pct": -0.5,
     "change": 18.2, "unit": "点"},
    {"display_name": "恒生指数", "code": "HSI", "price": 22006.64, "pct": 0.0,
     "change": 0.0, "unit": "点"}]})
check("format index down/flat", fmt == "上证指数报3619.74点，跌0.50%，跌了18.2点；恒生指数报22006.64点，平盘。", fmt)

gfmt = websearch.format_realtime({"kind": "gold", "quote": {"price": 3658.02, "pct": -0.99}, "usdcny": 6.703})
check("format realtime gold", gfmt == "国际现货黄金报3658.02美元/盎司，跌0.99%，按汇率折算约788元人民币一克。", gfmt)
gfmt2 = websearch.format_realtime({"kind": "gold", "quote": {"price": 3658.02, "pct": 0.0}, "usdcny": None})
check("format realtime gold flat", gfmt2 == "国际现货黄金报3658.02美元/盎司，持平。", gfmt2)
ffmt = websearch.format_realtime({"kind": "fx", "quote": {"rate": 6.703, "name": "在岸人民币"}})
check("format realtime fx", ffmt == "美元兑人民币报6.703，在岸人民币。", ffmt)


# ---------------- search cache + stock resolution (mocked) ----------------
orig_fetch = websearch._fetch_bing
orig_sug = websearch._suggest_candidates
orig_quote = websearch._quote_one
calls = {"fetch": 0}


def fake_fetch(query, limit=5):
    calls["fetch"] += 1
    return [{"title": "R1", "snippet": "S1", "url": "https://e.com/1", "source": "e.com"}]


websearch._fetch_bing = fake_fetch
websearch.clear_cache()
items1, cached1 = websearch.search("测试查询", 3)
items2, cached2 = websearch.search(" 测试查询 ", 3)
check("web search cache", cached1 is False and cached2 is True and calls["fetch"] == 1 and len(items1) == 1)

websearch.clear_cache()
websearch._suggest_candidates = lambda name: [
    {"market": "us", "code": "aapl.oq", "name": "苹果", "type": "GP"},
    {"market": "sh", "code": "600519", "name": "贵州茅台", "type": "GP-A"}]
websearch._quote_one = lambda code, name_hint="": {
    "code": code, "name": name_hint, "price": 100.0, "prev": 95.0,
    "change": 5.0, "pct": 5.26, "time": "x", "market": code[:2], "display_name": name_hint}
info = websearch.stock_info("贵州茅台股价")
check("stock resolves A share", info and info["mode"] == "stock" and info["quotes"][0]["code"] == "sh600519"
      and "贵州茅台" in websearch.format_stock(info), repr(info))
info = websearch.stock_info("苹果股价")
check("stock resolves US", info and info["quotes"][0]["code"] == "usAAPL" and info["quotes"][0]["market"] == "us",
      repr(info))
websearch._fetch_bing, websearch._suggest_candidates, websearch._quote_one = orig_fetch, orig_sug, orig_quote
websearch.clear_cache()

# ---------------- wake matcher ----------------
WAKE_YES = ("醒醒", "醒醒啊", "小千千", "小千千醒醒", "千千", "小倩倩", "倩倩", "小芊芊", "起床",
            "起床啦", "别睡了", "快醒醒", "星星", "在吗", "醒了吗",
            "喂", "喂喂", "醒啦", "快起来", "起来吧", "起床了", "小纤纤", "纤纤", "小迁迁", "别睡啦")
WAKE_NO = ("提醒", "提醒我吃药", "它这银行卡都有紧急冻结提醒，是吧？你花超了就紧给你冻了",
           "非常非常非常可以", "你们签字儿吧", "我今天吃药了", "现在几点了", "明天天气怎么样", "多少钱", "")
for t in WAKE_YES:
    check("wake yes: " + t, brain.is_wake_text(t))
for t in WAKE_NO:
    check("wake no: " + t, not brain.is_wake_text(t), repr(t))

# ---------------- wake ASR race (mocked engines) ----------------
orig = dict(cloud=brain.transcribe_cloud, local=brain.transcribe_local, mode=brain.ASR_MODE,
            hedge=brain.ASR_HEDGE_MS, wait=brain.ASR_WAKE_MS, key=brain.API_KEY,
            whisper=brain._whisper, dev=brain._asr_device, broken=brain._asr_hedge_broken)


def setup(cloud_fn, local_fn, wake_ms=500):
    brain.transcribe_cloud, brain.transcribe_local = cloud_fn, local_fn
    brain.ASR_MODE, brain.ASR_HEDGE_MS, brain.ASR_WAKE_MS = "cloud", 800, wake_ms
    brain.API_KEY, brain._whisper, brain._asr_device = "test-key", object(), "cuda"
    brain._asr_hedge_broken = False


def restore():
    brain.transcribe_cloud, brain.transcribe_local = orig["cloud"], orig["local"]
    brain.ASR_MODE, brain.ASR_HEDGE_MS, brain.ASR_WAKE_MS = orig["mode"], orig["hedge"], orig["wait"]
    brain.API_KEY, brain._whisper, brain._asr_device = orig["key"], orig["whisper"], orig["dev"]
    brain._asr_hedge_broken = orig["broken"]


# cloud quickly returns empty/嗯, local hears the wake word -> local must get a chance to win
def cloud_noise(path):
    time.sleep(0.03)
    return "嗯"


def local_wake(path):
    time.sleep(0.18)
    return "醒醒"


setup(cloud_noise, local_wake)
t0 = time.time()
out = brain.transcribe_wav("x.wav", {}, wake=True)
dt = time.time() - t0
check("wake: local rescues empty cloud", out == "醒醒" and 0.15 < dt < 0.45, (out, round(dt, 3)))

# cloud hears weak homophone, local hears real name first -> local wins early
setup(lambda p: (time.sleep(0.3), "小芊芊")[1], lambda p: (time.sleep(0.05), "小千千")[1])
t0 = time.time()
out = brain.transcribe_wav("x.wav", {}, wake=True)
check("wake: whichever wakes first wins", out == "小千千" and time.time() - t0 < 0.25, (out, round(time.time() - t0, 3)))

# neither result is a wake word -> keep non-empty normal transcript (so sleeping ignores it)
setup(lambda p: (time.sleep(0.03), "明天天气怎么样")[1], lambda p: (time.sleep(0.05), "明天天气怎么样")[1])
out = brain.transcribe_wav("x.wav", {}, wake=True)
check("wake: normal speech passes through for ignore", out == "明天天气怎么样", repr(out))

# cloud says wake, local noise -> cloud wins and returns without waiting for deadline
setup(lambda p: (time.sleep(0.04), "小千千")[1], lambda p: (time.sleep(0.6), "")[1])
t0 = time.time()
out = brain.transcribe_wav("x.wav", {}, wake=True)
check("wake: cloud wake immediate", out == "小千千" and time.time() - t0 < 0.25, (out, round(time.time() - t0, 3)))

# both empty -> empty, no crash
setup(lambda p: "", lambda p: "")
out = brain.transcribe_wav("x.wav", {}, wake=True)
check("wake: both empty", out == "", repr(out))
restore()

# ---------------- brain routing: sleep wake vs 提醒 ----------------
orig_tts = brain.add_tts
tts_calls = []
brain.add_tts = lambda result, reply, kind_tag="": (result.__setitem__("reply", reply), tts_calls.append(reply))


def reset_tts():
    tts_calls.clear()


reset_tts()
r = brain.process_text("提醒我吃药", sleeping=True)
check("sleeping: 提醒 is ignored", r["kind"] == "ignored" and r["action"] == "ignore" and not tts_calls, repr(r))
r = brain.process_text("醒醒", sleeping=True)
check("sleeping: 醒醒 wakes", r["kind"] == "wake" and r["action"] == "wake" and len(tts_calls) == 1, repr(r))
r = brain.process_text("小芊芊", sleeping=True)
check("sleeping: ASR name variant wakes", r["kind"] == "wake" and r["action"] == "wake", repr(r))

# ---------------- brain D4 routing (mocked search / LLM / TTS) ----------------
orig_wsearch = websearch.search
orig_wstock = websearch.stock_info
orig_llm = brain._search_llm_reply
websearch.stock_info = lambda text: None
websearch.search = lambda query, limit=4: ([
    {"title": "马斯克简介", "snippet": "埃隆·马斯克是特斯拉和SpaceX的负责人。", "url": "u", "source": "e.com"}],
    False)
brain._search_llm_reply = lambda query, results: "马斯克是特斯拉和SpaceX的老板，用户。"
reset_tts()
r = brain.process_text("帮我搜一下马斯克是谁")
check("D4 web route", r["kind"] == "search" and r["reply"] == "马斯克是特斯拉和SpaceX的老板，用户。"
      and r["search"]["mode"] == "web" and r["search"]["cached"] is False
      and r["search"]["results"][0]["title"] == "马斯克简介", repr(r.get("search")))
check("D4 web route does not change mood", "mood" not in r, repr(r.get("mood")))

orig_rt = websearch.realtime_info
websearch.realtime_info = lambda text: {"kind": "gold", "quote": {"price": 3658.02, "pct": -0.99}, "usdcny": 6.703}
r = brain.process_text("现在金价多少")
check("D4 realtime gold route", r["kind"] == "search" and r["search"]["mode"] == "realtime"
      and r["reply"] == "国际现货黄金报3658.02美元/盎司，跌0.99%，按汇率折算约788元人民币一克。",
      repr(r.get("reply")))
websearch.realtime_info = orig_rt

websearch.search = lambda query, limit=4: ([
    {"title": "T", "snippet": "S", "url": "https://x.test/a", "source": "x.test"}], True)
r = brain.process_text("今天有什么新闻")
check("D4 news cached meta", r["kind"] == "search" and r["search"]["query"] == "今天新闻"
      and r["search"]["cached"] is True, repr(r.get("search")))

websearch.search = lambda query, limit=4: ([], False)
r = brain.process_text("今天有什么新闻")
check("D4 empty results falls back", r["kind"] == "search" and r["reply"] in brain.SEARCH_EMPTY_LINES,
      repr(r.get("reply")))

websearch.search = lambda query, limit=4: (_ for _ in ()).throw(RuntimeError("offline"))
r = brain.process_text("今天有什么新闻")
check("D4 network failure line", r["kind"] == "search" and r["reply"] in brain.SEARCH_FAIL_LINES
      and "offline" in r["search"].get("err", ""), repr(r.get("reply")))

websearch.stock_info = lambda text: {"mode": "stock", "quotes": [
    {"display_name": "贵州茅台", "code": "600519", "price": 1516.44, "pct": 2.02,
     "change": 30.04, "unit": "元"}]}
r = brain.process_text("贵州茅台股价")
check("D4 stock route deterministic", r["kind"] == "search" and r["reply"] ==
      "贵州茅台（600519）报1516.44元，涨2.02%，涨了30.04元。" and r["search"]["mode"] == "stock",
      repr(r.get("reply")))

websearch.search, websearch.stock_info, brain._search_llm_reply = orig_wsearch, orig_wstock, orig_llm

# existing hard intents still win over D4
for phrase in ("今天几号", "我在哪个地区", "账本"):
    r = brain.process_text(phrase)
    check("existing intent not stolen: " + phrase, r["kind"] != "search", r["kind"])
brain.add_tts = orig_tts

print("\n%s" % ("ALL PASS" if not fails else "FAILED: " + ", ".join(fails)))
sys.exit(1 if fails else 0)
