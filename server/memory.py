# -*- coding: utf-8 -*-
"""D1 long-term memory: user preferences, important dates, routines, facts (SQLite).

Stdlib only (no import brain). Data lives in server/memory.db.
Voice: "记住我喜欢喝冰美式" / "你记得我什么" / "忘掉我喜欢喝冰美式"; chats are
also scanned for first-person statements like "我喜欢…"/"我每天…".
"""
import os
import re
import sqlite3
import threading
import time
from pathlib import Path

_DATA_DIR = Path(os.environ.get("QIANQIAN_DATA_DIR") or Path(__file__).resolve().parent)
_DATA_DIR.mkdir(parents=True, exist_ok=True)
DB = _DATA_DIR / "memory.db"
_lock = threading.RLock()
KINDS = ("pref", "date", "routine", "fact")
KIND_LABEL = {"pref": "偏好", "date": "重要日期", "routine": "作息", "fact": "其他"}
MAX_TEXT = 60
MAX_ITEMS = 300
CONTEXT_MAX = 6

_SCHEMA = """CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT 'fact',
    text TEXT NOT NULL,
    norm TEXT NOT NULL UNIQUE,
    source TEXT NOT NULL DEFAULT 'voice',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    hits INTEGER NOT NULL DEFAULT 0,
    last_hit REAL NOT NULL DEFAULT 0
)"""


def _conn():
    c = sqlite3.connect(str(DB), timeout=5)
    c.row_factory = sqlite3.Row
    return c


def _run(fn):
    with _lock:
        c = _conn()
        try:
            c.execute(_SCHEMA)
            return fn(c)
        finally:
            c.close()


def _clean(text):
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    t = t.strip("，。！？、；：,.!?;:…~～")
    if not t:
        raise ValueError("内容不能为空")
    if len(t) > MAX_TEXT:
        raise ValueError("内容最多 %d 个字" % MAX_TEXT)
    return t


def _norm(text):
    return re.sub(r"[\s，。！？、；：,.!?;:…~～\"'“”‘’()（）]", "", str(text or "")).lower()


def _like(s):
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _row(r):
    if r is None:
        return None
    return {"id": r["id"], "kind": r["kind"], "text": r["text"], "source": r["source"],
            "created_at": r["created_at"], "updated_at": r["updated_at"],
            "hits": r["hits"], "last_hit": r["last_hit"]}


_DATE_RE = re.compile(r"(生日|纪念日|周年|节日|每年|\d{1,2}月\d{1,2}[号日]|"
                      r"[一二三四五六七八九十]{1,3}月[一二三四五六七八九十\d]{1,3}[号日])")
_PREF_RE = re.compile(r"(喜欢|最爱|爱吃|爱喝|爱看|爱听|不爱|讨厌|不吃|不喝|不碰|忌口|过敏|偏好|口味|受不了)")
_ROUTINE_RE = re.compile(r"(每天|每晚|每早|每周|每个月|每月|平时|通常|一般|习惯|经常|作息|熬夜)")


def infer_kind(text):
    s = str(text or "")
    if _DATE_RE.search(s):
        return "date"
    if _PREF_RE.search(s):
        return "pref"
    if _ROUTINE_RE.search(s):
        return "routine"
    return "fact"


def add(kind, text, source="voice", now=None):
    now = time.time() if now is None else now
    text = _clean(text)
    kind = str(kind or "").strip().lower()
    if kind not in KINDS:
        kind = infer_kind(text)
    norm = _norm(text)
    if not norm:
        raise ValueError("内容不能为空")

    def _do(c):
        cur = c.execute("SELECT * FROM memories WHERE norm=?", (norm,)).fetchone()
        if cur:
            if cur["kind"] != kind:
                c.execute("UPDATE memories SET kind=?, updated_at=? WHERE id=?",
                          (kind, now, cur["id"]))
                c.commit()
            r = c.execute("SELECT * FROM memories WHERE id=?", (cur["id"],)).fetchone()
            return {"item": _row(r), "dup": True}
        cur = c.execute(
            "INSERT INTO memories(kind,text,norm,source,created_at,updated_at) VALUES(?,?,?,?,?,?)",
            (kind, text, norm, source or "voice", now, now))
        nid = cur.lastrowid
        cnt = c.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
        if cnt > MAX_ITEMS:
            c.execute("DELETE FROM memories WHERE id IN "
                      "(SELECT id FROM memories ORDER BY updated_at ASC, id ASC LIMIT ?)",
                      (cnt - MAX_ITEMS,))
        c.commit()
        r = c.execute("SELECT * FROM memories WHERE id=?", (nid,)).fetchone()
        return {"item": _row(r), "dup": False}

    return _run(_do)


def update(mid, patch):
    try:
        mid = int(mid)
    except (TypeError, ValueError):
        return None

    def _do(c):
        cur = c.execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone()
        if not cur:
            return None
        kind = cur["kind"]
        text = cur["text"]
        if patch.get("kind"):
            k = str(patch["kind"]).strip().lower()
            if k not in KINDS:
                raise ValueError("未知的记忆分类")
            kind = k
        if patch.get("text") is not None:
            text = _clean(patch["text"])
        norm = _norm(text)
        dup = c.execute("SELECT * FROM memories WHERE norm=? AND id<>?", (norm, mid)).fetchone()
        if dup:
            raise ValueError("已经有一条一样的记忆了")
        c.execute("UPDATE memories SET kind=?, text=?, norm=?, updated_at=? WHERE id=?",
                  (kind, text, norm, time.time(), mid))
        c.commit()
        return _row(c.execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone())

    return _run(_do)


def get(mid):
    try:
        mid = int(mid)
    except (TypeError, ValueError):
        return None
    return _run(lambda c: _row(c.execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone()))


def list_items():
    return _run(lambda c: [_row(r) for r in
                           c.execute("SELECT * FROM memories ORDER BY id DESC").fetchall()])


def count():
    return _run(lambda c: c.execute("SELECT COUNT(*) FROM memories").fetchone()[0])


def delete(mid):
    try:
        mid = int(mid)
    except (TypeError, ValueError):
        return False

    def _do(c):
        cur = c.execute("DELETE FROM memories WHERE id=?", (mid,))
        c.commit()
        return cur.rowcount > 0

    return _run(_do)


def delete_matching(query):
    q = _norm(query)
    if not q:
        return 0

    def _do(c):
        cur = c.execute("DELETE FROM memories WHERE norm LIKE ? ESCAPE '\\'",
                        ("%" + _like(q) + "%",))
        c.commit()
        return cur.rowcount

    return _run(_do)


def clear():
    def _do(c):
        cur = c.execute("DELETE FROM memories")
        c.commit()
        return cur.rowcount

    return _run(_do)


# ---------------- prompt retrieval ----------------
_STOP = set("的了是我你他她它吗呢吧啊呀就都也在有和与跟把被给让这那哪个么很太要会能可以请帮吗嘛哦呃啥")


def _tokens(text):
    s = _norm(text)
    toks = []
    for w in re.findall(r"[a-z0-9]{2,}", s):
        if w not in toks:
            toks.append(w)
    for run in re.findall(r"[\u4e00-\u9fff]+", s):
        run = "".join(ch for ch in run if ch not in _STOP)
        if len(run) >= 2:
            for i in range(len(run) - 1):
                bg = run[i:i + 2]
                if bg not in toks:
                    toks.append(bg)
        elif run and run not in toks:
            toks.append(run)
    return toks[:16]


def relevant(user_text, limit=CONTEXT_MAX):
    toks = _tokens(user_text)

    def _do(c):
        rows = c.execute("SELECT * FROM memories ORDER BY updated_at DESC").fetchall()
        scored = []
        for r in rows:
            n = r["norm"]
            sc = sum(1 for tok in toks if tok and tok in n)
            if sc > 0:
                scored.append((sc, r["updated_at"], r))
        scored.sort(key=lambda x: (-x[0], -x[1]))
        out = [_row(x[2]) for x in scored[:limit]]
        if out:
            c.executemany("UPDATE memories SET hits=hits+1, last_hit=? WHERE id=?",
                          [(time.time(), it["id"]) for it in out])
            c.commit()
        return out

    return _run(_do)


def _extras(seen, need):
    def _do(c):
        more = []
        for r in c.execute("SELECT * FROM memories WHERE kind='date' ORDER BY id ASC").fetchall():
            if r["id"] not in seen and len(more) < need:
                more.append(_row(r))
        if len(more) < need:
            for r in c.execute("SELECT * FROM memories ORDER BY updated_at DESC LIMIT ?",
                               (need + len(seen) + 2,)).fetchall():
                if len(more) >= need:
                    break
                if r["id"] in seen or any(m["id"] == r["id"] for m in more):
                    continue
                more.append(_row(r))
        return more

    return _run(_do)


def context(user_text="", limit=CONTEXT_MAX):
    items = []
    if (user_text or "").strip():
        items = relevant(user_text, limit=max(1, limit - 2))
    seen = {it["id"] for it in items}
    if len(items) < limit:
        items += _extras(seen, limit - len(items))
    picked = []
    total = 0
    for it in items:
        if len(picked) >= limit:
            break
        t = it["text"]
        if picked and total + len(t) > 220:
            break
        picked.append(it)
        total += len(t)
    if not picked:
        return ""
    lines = "\n".join("- " + it["text"] for it in picked)
    return ("【长期记忆·关于用户】以下是之前记下的关于用户的事（可能不完整，只在相关时自然使用，"
            "别生硬罗列，不要说“根据记忆库”，也别编造没记过的事）：\n" + lines)


# ---------------- voice intents ----------------
_LIST_TRIGGERS = ("你记得我什么", "你记得什么", "你记得哪些", "你记住了什么", "你还记得我什么",
                  "你记得关于我的", "你知道我什么", "记忆列表", "我的记忆", "有哪些记忆",
                  "你记住了哪些", "你记得我什么事", "你都记得我什么", "记得我哪些")
_CLEAR_TRIGGERS = ("清空所有记忆", "清空记忆", "清空全部记忆", "把记忆全忘掉", "把记忆都忘掉",
                   "把所有记忆删掉", "把所有记忆都删掉", "记忆全清空", "忘掉所有记忆",
                   "忘记所有记忆", "记忆全忘掉")
_ADD_RE = re.compile(
    r"^(?:那个|对了|我跟你说|跟你说|请|麻烦)?(?:你)?(?:帮我|给我)?(?:要|可要|一定)?(?:好好)?"
    r"(?:记住|记一下|记下来|记下|记着|记牢|别忘了)(?:[啊哦呀吧：:，,\s]+)?(.*)$")
_TRAIL_RE = re.compile(r"(哦|啊|呀|吧|哈|呢|嘛|好吗|好不好|行吗|可以吗|记住了|别忘了|知道吗|懂吗|行不行|。|！|!|？|\?)+$")
_LEAD_RE = re.compile(r"^(?:嗯|那个|对了|我跟你说|跟你说|就是|其实|还有)[，,。.\s]*")


def parse_voice(text):
    compact = re.sub(r"\s+", "", str(text or ""))
    if not compact:
        return None
    cp = compact.strip("，。！？、,.!?")
    if any(t in compact for t in _CLEAR_TRIGGERS):
        return {"mode": "clear"}
    m = _ADD_RE.match(cp)
    if m:
        content = m.group(1)
        content = _LEAD_RE.sub("", content)
        content = _TRAIL_RE.sub("", content).strip(" ，,。.！!？?")
        content = _LEAD_RE.sub("", content)
        if not content or len(content) < 2:
            return {"mode": "add_empty"}
        if len(content) > MAX_TEXT:
            return {"mode": "add_long", "text": content[:MAX_TEXT]}
        return {"mode": "add", "kind": infer_kind(content), "text": content}
    if any(t in compact for t in _LIST_TRIGGERS):
        return {"mode": "list"}
    q = re.sub(r"^(?:请|麻烦)?(?:你)?(?:帮我|给我)?", "", cp)
    if q.startswith(("忘掉", "忘记", "别记着", "别再记", "删掉", "删除", "把", "关于")) and (
            "忘" in q or "记忆" in q or q.startswith(("删掉", "删除"))):
        q = re.sub(r"^(?:关于|忘掉|忘记|别记着|别再记|删掉记忆|删除记忆|删掉|删除|把)", "", q)
        q = q.replace("关于", "")
        for _ in range(4):
            nq = re.sub(r"^(?:的)", "", q)
            nq = re.sub(r"(?:的记忆|的这件事|这件事|那件事|记忆|忘掉|忘了|忘了吧|忘记了|删掉|删除|[吧了啊呀])+$",
                        "", nq).strip()
            if nq == q:
                break
            q = nq
        q = q.strip(" ，,。.！!？?")
        if len(q) < 2:
            return {"mode": "forget_empty"}
        return {"mode": "forget", "query": q[:MAX_TEXT]}
    return None


# ---------------- passive extraction from chat ----------------
_Q_RE = re.compile(r"吗|？|\?|什么|啥|哪|谁|怎么|为什么|多少|几|能不能|是不是|有没有|要不要|好不好|可以吗|行吗|记得")
_AUTO_RULES = (
    ("date", re.compile(r"^我.{0,8}(?:生日|纪念日|周年)(?:是|在|为)?.{1,24}$")),
    ("pref", re.compile(r"^我.{0,10}(?:喜欢|爱吃|爱喝|爱看|爱听|最爱|讨厌|不爱|不吃|不喝|不碰|忌口|过敏|受不了).{1,24}$")),
    ("routine", re.compile(r"^我.{0,10}(?:每天|每晚|每早|每周|平时|通常|一般|习惯|经常).{1,30}$")),
    ("fact", re.compile(r"^(?:我叫|我的名字(?:是|叫)).{1,12}$")),
)
_CLAUSE_SPLIT = re.compile(r"[，,。.!！？?；;\n]+")


def auto_extract(text, source="chat"):
    added = []
    for raw in _CLAUSE_SPLIT.split(str(text or "")):
        c = raw.strip()
        c = _LEAD_RE.sub("", c).strip()
        if len(c) < 4 or len(c) > 44:
            continue
        if _Q_RE.search(c):
            continue
        kind = None
        for k, rx in _AUTO_RULES:
            if rx.match(c):
                kind = k
                break
        if not kind:
            continue
        try:
            r = add(kind, c, source=source)
        except ValueError:
            continue
        if not r.get("dup"):
            added.append({"kind": kind, "text": c, "source": source})
    return added
