# -*- coding: utf-8 -*-
"""Unit tests for server/memory.py (D1 long-term memory)."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
tmp = Path(tempfile.mkdtemp(prefix="xqq_mem_test_"))
import memory

memory.DB = tmp / "memory.db"
fails = []


def check(name, cond, detail=""):
    if cond:
        print("PASS", name, detail)
    else:
        fails.append(name)
        print("FAIL", name, detail)


# ---------- add / infer / dedupe / list ----------
r = memory.add("", "我喜欢喝冰美式")
check("add pref inferred", r["item"]["kind"] == "pref" and r["item"]["text"] == "我喜欢喝冰美式" and not r["dup"], r)
r2 = memory.add("pref", "我喜欢喝冰美式")
check("dup detected", r2["dup"] and r2["item"]["id"] == r["item"]["id"], r2)
r = memory.add("", "我生日是5月20号")
check("infer date", r["item"]["kind"] == "date", r)
r = memory.add("", "我每天晚上十一点睡觉")
check("infer routine", r["item"]["kind"] == "routine", r)
r = memory.add("", "我在软件公司上班")
check("infer fact", r["item"]["kind"] == "fact", r)
check("count 4", memory.count() == 4, memory.count())
r = memory.add("pref", "x" * 61) if False else None
try:
    memory.add("pref", "x" * 61)
    check("too long rejected", False)
except ValueError:
    check("too long rejected", True)
try:
    memory.add("pref", "  ，。 ")
    check("empty rejected", False)
except ValueError:
    check("empty rejected", True)

items = memory.list_items()
check("list newest first", [i["text"] for i in items][0] == "我在软件公司上班", [i["id"] for i in items])

# ---------- update / delete / matching / clear ----------
mid = items[-1]["id"]
u = memory.update(mid, {"kind": "fact", "text": "我喜欢喝热美式"})
check("update ok", u and u["kind"] == "fact" and u["text"] == "我喜欢喝热美式", u)
check("update missing", memory.update(99999, {"text": "a"}) is None)
try:
    memory.update(mid, {"kind": "weird"})
    check("update bad kind", False)
except ValueError:
    check("update bad kind", True)
try:
    memory.update(mid, {"text": "我生日是5月20号"})
    check("update dup rejected", False)
except ValueError:
    check("update dup rejected", True)
check("get ok", memory.get(mid)["text"] == "我喜欢喝热美式")
check("get bad id", memory.get("abc") is None)

a = memory.add("fact", "测试临时记忆一号")
b = memory.add("fact", "测试临时记忆二号")
n = memory.delete_matching("临时记忆")
check("delete_matching 2", n == 2 and memory.count() == 4, (n, memory.count()))
check("delete one", memory.delete(a["item"]["id"]) is False, "already removed")
check("delete missing", memory.delete(424242) is False)

# ---------- context / relevant ----------
ctx = memory.context("我想喝热美式，有什么推荐")
check("context matches coffee pref", "热美式" in ctx and "长期记忆" in ctx and "用户" in ctx, ctx)
before_hits = memory.get(mid)["hits"]
memory.context("我想喝热美式")
check("relevant bumps hits", memory.get(mid)["hits"] > before_hits, memory.get(mid)["hits"])
ctx2 = memory.context("今天好无聊")
check("context always carries date", "生日" in ctx2, ctx2)
ctx0 = memory.context("")
check("empty query still has context", "生日" in ctx0, ctx0)
check("no memories -> empty ctx", memory.clear() == 4 and memory.context("咖啡") == "", memory.count())

# ---------- parse_voice ----------
cases = [
    ("记住我喜欢喝冰美式", "add", {"kind": "pref", "text": "我喜欢喝冰美式"}),
    ("你记住啊，我生日是五月二十号", "add", {"kind": "date", "text": "我生日是五月二十号"}),
    ("记一下我每天晚上十一点睡觉", "add", {"kind": "routine", "text": "我每天晚上十一点睡觉"}),
    ("帮我记住我对香菜过敏哦", "add", {"kind": "pref", "text": "我对香菜过敏"}),
    ("别忘了周五要交报告", "add", {"kind": "fact", "text": "周五要交报告"}),
    ("你记得我什么", "list", {}),
    ("你还记得我什么事", "list", {}),
    ("忘掉我喜欢喝冰美式", "forget", {"query": "我喜欢喝冰美式"}),
    ("把香菜的记忆删掉", "forget", {"query": "香菜"}),
    ("关于香菜忘掉吧", "forget", {"query": "香菜"}),
    ("清空所有记忆", "clear", {}),
    ("记住", "add_empty", {}),
    ("忘掉", "forget_empty", {}),
]
for text, mode, extra in cases:
    p = memory.parse_voice(text)
    ok = p is not None and p.get("mode") == mode and all(p.get(k) == v for k, v in extra.items())
    check("parse %s" % text, ok, p)
check("parse long", (memory.parse_voice("记住" + "我" * 70) or {}).get("mode") == "add_long")
for text in ("今天天气怎么样", "放首歌", "记一笔 奶茶22块", "十分钟后提醒我喝水", "我喜欢喝奶茶", "你记得我喜欢喝什么吗", "你好呀"):
    p = memory.parse_voice(text)
    check("non-match %s" % text, p is None, p)

# ---------- auto_extract ----------
added = memory.auto_extract("对了，我喜欢喝冰美式，我每天早上七点起床")
kinds = sorted(x["kind"] for x in added)
check("auto extract 2", len(added) == 2 and "pref" in kinds and "routine" in kinds, added)
again = memory.auto_extract("我喜欢喝冰美式")
check("auto dup skipped", again == [], again)
q = memory.auto_extract("我喜欢喝什么？")
check("auto skips question", q == [], q)
t = memory.auto_extract("我生日是五月二十号，我叫用户")
check("auto date+fact", sorted(x["kind"] for x in t) == ["date", "fact"], t)
x = memory.auto_extract("你喜欢喝奶茶")
check("auto ignores about assistant", x == [], x)
check("auto nonsense skipped", memory.auto_extract("今天好累啊") == [])
check("dedupe after clear", memory.clear() >= 4 and memory.auto_extract("我喜欢喝冰美式")[0]["source"] == "chat")

# ---------- brain prompt injection (fake HTTP) ----------
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
import brain

brain.memory.DB = tmp / "memory_brain.db"
brain.memory.add("pref", "我喜欢喝冰美式")
captured = {}


class FakeResp(object):
    def raise_for_status(self):
        pass

    def json(self):
        return {"choices": [{"message": {"content": "本小姐记住了。"}}]}


def fake_post(url, headers=None, json=None, timeout=None):
    captured["messages"] = json["messages"]
    return FakeResp()


orig_post = brain.HTTP.post
brain.HTTP.post = fake_post
try:
    brain._history.clear()
    brain.qwen_reply("我喜欢喝什么好呢")
finally:
    brain.HTTP.post = orig_post
    brain._history.clear()
sys_msgs = "\n".join(m["content"] for m in captured.get("messages", []) if m["role"] == "system")
check("brain injects memory ctx", "长期记忆" in sys_msgs and "我喜欢喝冰美式" in sys_msgs, sys_msgs[-120:])
check("brain keeps user last", captured["messages"][-1]["role"] == "user" and captured["messages"][-1]["content"] == "我喜欢喝什么好呢")

# ---------- brain voice routing result (no TTS/API) ----------
brain.add_tts = lambda result, reply, kind_tag="": (result.__setitem__("reply", reply), result.__setitem__("audios", ["fake.wav"]))
res = {"ok": 1, "action": "none", "audios": [], "text": "记住我喜欢吃火锅"}
out = brain._memory_voice_result(res, brain.memory.parse_voice("记住我喜欢吃火锅"))
check("brain voice add reply", out["kind"] == "memory" and "火锅" in out["reply"] and out["audios"], out)
out = brain._memory_voice_result({"action": "none", "audios": [], "text": "你记得我什么"},
                                 brain.memory.parse_voice("你记得我什么"))
check("brain voice list reply", "本小姐记着2件事" in out["reply"] and "火锅" in out["reply"] and "冰美式" in out["reply"], out)
out = brain._memory_voice_result({"action": "none", "audios": [], "text": "忘掉冰美式"},
                                 brain.memory.parse_voice("忘掉我喜欢喝冰美式"))
check("brain voice forget reply", "忘掉了" in out["reply"] and out["memory"]["removed"] == 1, out)

print("\n%s (%d failed)" % ("ALL PASSED" if not fails else "FAILED", len(fails)))
sys.exit(1 if fails else 0)
