# -*- coding: utf-8 -*-
"""Offline mini-games and bedtime content for 小千千 (E3).

Stateful games keep a single in-memory session (rps / guess) with an idle
timeout; content generators (story / joke) are stateless apart from rotation.
Pure stdlib, no imports from brain.py, rng/now injectable for tests.
"""
import random
import re
import threading
import time

_SESSION_TIMEOUT = 240.0
_LOCK = threading.RLock()
_SESSION = {"type": None, "ts": 0.0}
_LAST_CONTENT = {"kind": None}
_rotary_last = {}

_MOVE_WORDS = (
    ("石头", ("石头", "锤子", "拳头")),
    ("剪刀", ("剪刀", "剪子",)),
    ("布", ("布", "包袱", "手帕")),
)
_BEATS = {"石头": "剪刀", "剪刀": "布", "布": "石头"}

_RPS_START_RE = re.compile(r"(猜拳|石头剪刀布|石头剪子布|剪刀石头布|剪刀剪子布|包剪锤|比划比划)")
_GUESS_START_RE = re.compile(r"(猜数字|猜个数|猜一个数字|猜个数字|数字游戏|玩猜数字)")
_STORY_RE = re.compile(r"(睡前故事|讲个故事|讲一个故事|讲故事|讲个童话|哄我睡觉|哄睡|再讲一个故事)")
_JOKE_RE = re.compile(r"(冷笑话|讲个笑话|讲一个笑话|来个笑话|说个笑话|来段笑话|再讲个笑话|再讲一个笑话)")
_AGAIN_RE = re.compile(r"^(再讲一个|再来一个|换一个故事|再换个故事)[吧呀啊]?$")
_QUIT_RE = re.compile(r"^(不玩了|不猜了|不想玩了|不玩了啦|退出游戏|结束游戏|不玩了不玩了)[吧啦呀]?$")
_RPS_MOVE_RE = re.compile(
    r"^(?:我出|我选|我猜|那就|就|出|来|我)?(石头|锤子|拳头|剪刀|剪子|布|包袱|手帕)(?:吧|呀|啊|了|呢)?$")
_GUESS_NUM_RE = re.compile(r"^(?:我猜|猜|是|那就是)?(\d{1,3})(?:吗|吧|呀)?$")

_STORIES = (
    "从前有只小狐狸，总喜欢数天上的星星。有一天，一颗小星星掉进了它的窗台，眨着眼睛说，我是来陪你睡觉的。"
    "小狐狸把星星抱进被窝，窗外的风也轻了下来。晚安，用户，星星都替你盖好被子了。",
    "月亮每天夜里都要给睡不着的小朋友送信。今晚它敲了敲窗户，递给用户一封用月光写的信，信上只有一个字：乖。"
    "月亮说，快闭眼吧，本小姐还要赶去下一家呢。晚安。",
    "从前有一盏小夜灯，总嫌自己不够亮。一朵云飘过来说，我替你挡着黑夜吧。"
    "小夜灯就安安静静地亮着，一眨一眨的，像在数用户的呼吸。数着数着，天就亮了。晚安。",
    "小熊每晚都要抱着它的星星枕头才肯睡。今晚枕头丢在森林里啦，萤火虫们排着队，替它把回家的路照亮。"
    "小熊说，谢谢你们。萤火虫说，不用谢，快去睡吧，用户也困啦。",
)

_JOKES = (
    "为什么数学书总是很忧郁？因为它有太多的问题。听得懂吗？听不懂就早点睡。",
    "小企鹅问妈妈，我是不是充话费送的？妈妈说，别瞎想，你是本小姐捡来的。哼，逗你的。",
    "有人问我，你和星星有什么区别？本小姐想了想，星星在天上，你在本小姐旁边赶不走。",
    "为什么电脑总是很冷？因为它开了一整个冬天的窗。好啦，笑一下就睡吧。",
    "小明说他昨晚梦到自己变成了一支铅笔。本小姐说，那你今天可别写错字，写错了要挨削的。",
)

_RPS_LINES = {
    "prompt": (
        "来呀，石头剪刀布，本小姐可不会让着你。出拳！",
        "哼哼，本小姐手气正旺。石头、剪刀、布，来吧！",
    ),
    "draw": (
        "你也出{user}？本小姐也出{her}，平局，再来一次！",
        "居然都是{user}，平局，再猜一次拳！",
    ),
    "user": (
        "你出{user}，本小姐出{her}，这局算你的。",
        "哼，{user}克{her}，这局你赢了。",
    ),
    "cpu": (
        "本小姐出{her}，你出{user}，这局我赢了，嘿嘿。",
        "{her}克{user}，这局归本小姐。",
    ),
    "user_final": (
        "你出{user}，本小姐出{her}，这局你也拿走。哼，你赢啦，下次本小姐不让了。",
        "哎呀，{user}克{her}，你赢了，算你厉害。",
    ),
    "cpu_final": (
        "本小姐出{her}，你出{user}，本小姐赢啦，服不服？",
        "{her}克{user}，三局两胜，本小姐收工！",
    ),
    "quit": (
        "好，收工，想玩再喊本小姐。",
        "哼，玩一半就跑，行吧，收工。",
    ),
}

_GUESS_LINES = {
    "prompt": (
        "来猜数字！本小姐心里想了一个1到100的整数，来猜猜看？",
        "猜数字呀，本小姐挑好数了，1到100，开始猜！",
    ),
    "small": (
        "小了，再大一点。",
        "太小啦，往上猜。",
        "低了低了，再往上一点。",
    ),
    "big": (
        "大了，往小一点猜。",
        "太高啦，降一点。",
        "大了大了，往下猜。",
    ),
    "near_small": (
        "就快摸到边了，再大一点点。",
        "很接近了，往上再挪一点。",
    ),
    "near_big": (
        "就快挨着了，再小一点点。",
        "很接近了，往下再挪一点。",
    ),
    "win": (
        "猜对了！你猜了{tries}次，哼，还算有点本事。",
        "就是{num}！{tries}次就中，你是不是偷看了本小姐的心思？",
        "对啦，就是{num}，用了{tries}次。不错嘛。",
    ),
    "win_first": (
        "一次就中？你是不是偷看了本小姐的心思！",
        "第一下就猜中，运气太好了吧！",
    ),
    "range": (
        "本小姐说的是1到100的整数，别捣乱，再猜！",
    ),
    "quit": (
        "不猜啦？本小姐的答案是{num}，下次再战。",
        "这就不玩了？答案是{num}，记住咯。",
    ),
}


def _compact(text):
    return re.sub(r"[\s，。！？、,.!?~～…\"'“”‘’]+", "", (text or "").strip())


def _expire_locked(now):
    if _SESSION["type"] and now - _SESSION["ts"] > _SESSION_TIMEOUT:
        _SESSION["type"] = None
        _SESSION["ts"] = 0.0


def _rotary(pool, idx_key, rng):
    n = len(pool)
    i = rng.randrange(n)
    with _LOCK:
        last = _rotary_last.get(idx_key, -1)
        if n > 1 and i == last:
            i = (i + 1) % n
        _rotary_last[idx_key] = i
    return pool[i]


def _story(rng):
    return _rotary(_STORIES, "story", rng)


def _joke(rng):
    return _rotary(_JOKES, "joke", rng)


def parse_trigger(text, now=None, rng=None):
    """Detect a phrase that starts a game / tells a story or joke."""
    now = time.time() if now is None else now
    rng = rng or random
    s = _compact(text)
    if not s:
        return None
    if _JOKE_RE.search(s):
        with _LOCK:
            _LAST_CONTENT["kind"] = "joke"
            _SESSION["type"] = None
        return {"ok": True, "type": "joke", "reply": _joke(rng)}
    if _STORY_RE.search(s):
        with _LOCK:
            _LAST_CONTENT["kind"] = "story"
            _SESSION["type"] = None
        return {"ok": True, "type": "story", "reply": _story(rng)}
    if _AGAIN_RE.match(s):
        with _LOCK:
            kind = _LAST_CONTENT["kind"] or "story"
        if kind == "joke":
            return {"ok": True, "type": "joke", "reply": _joke(rng)}
        with _LOCK:
            _LAST_CONTENT["kind"] = "story"
        return {"ok": True, "type": "story", "reply": _story(rng)}
    if _RPS_START_RE.search(s):
        with _LOCK:
            _SESSION.clear()
            _SESSION.update({"type": "rps", "ts": now, "score": [0, 0], "round": 0})
        return {"ok": True, "type": "rps", "reply": rng.choice(_RPS_LINES["prompt"]),
                "score": [0, 0], "round": 0}
    if _GUESS_START_RE.search(s):
        secret = rng.randint(1, 100)
        with _LOCK:
            _SESSION.clear()
            _SESSION.update({"type": "guess", "ts": now, "secret": secret, "tries": 0})
        return {"ok": True, "type": "guess", "reply": rng.choice(_GUESS_LINES["prompt"]),
                "tries": 0}
    return None


def _rps_move(s):
    m = _RPS_MOVE_RE.match(s)
    if not m:
        return None
    w = m.group(1)
    for canon, words in _MOVE_WORDS:
        if w in words:
            return canon
    return None


def _handle_rps(s, now, rng):
    move = _rps_move(s)
    if move is None:
        with _LOCK:
            _SESSION["type"] = None
        return None
    with _LOCK:
        st = dict(_SESSION)
        st["ts"] = now
        _SESSION.update(st)
    her = rng.choice(("石头", "剪刀", "布"))
    score = list(st.get("score") or [0, 0])
    rounds = int(st.get("round") or 0) + 1
    if move == her:
        reply = rng.choice(_RPS_LINES["draw"]).format(user=move, her=her)
        winner = None
    elif _BEATS[move] == her:
        score[0] += 1
        winner = "user" if score[0] >= 2 else None
        key = "user_final" if winner else "user"
        reply = rng.choice(_RPS_LINES[key]).format(user=move, her=her)
    else:
        score[1] += 1
        winner = "cpu" if score[1] >= 2 else None
        key = "cpu_final" if winner else "cpu"
        reply = rng.choice(_RPS_LINES[key]).format(user=move, her=her)
    if winner:
        with _LOCK:
            _SESSION["type"] = None
        tail = ""
    else:
        tail = "现在%d比%d，%s" % (
            score[0], score[1], "再来！" if move != her else "出拳！")
        with _LOCK:
            _SESSION["score"] = score
            _SESSION["round"] = rounds
    out = {"ok": True, "type": "rps", "reply": reply + tail, "user_move": move,
           "cpu_move": her, "score": score, "round": rounds}
    if winner:
        out["winner"] = winner
    return out


def _handle_guess(s, now, rng):
    m = _GUESS_NUM_RE.match(s)
    if not m:
        with _LOCK:
            _SESSION["type"] = None
        return None
    n = int(m.group(1))
    with _LOCK:
        secret = int(_SESSION.get("secret") or 0)
        tries = int(_SESSION.get("tries") or 0)
        if not (1 <= n <= 100):
            _SESSION["ts"] = now
            return {"ok": True, "type": "guess", "reply": rng.choice(_GUESS_LINES["range"]),
                    "guess": n, "tries": tries}
        tries += 1
        _SESSION["ts"] = now
        _SESSION["tries"] = tries
        _SESSION["secret"] = secret
        if n == secret:
            _SESSION["type"] = None
    if n == secret:
        key = "win_first" if tries == 1 else "win"
        reply = rng.choice(_GUESS_LINES[key]).format(num=secret, tries=tries)
        return {"ok": True, "type": "guess", "reply": reply, "guess": n,
                "tries": tries, "secret": secret, "winner": "user"}
    diff = secret - n
    if diff > 0:
        key = "near_small" if diff <= 3 else "small"
    else:
        key = "near_big" if -diff <= 3 else "big"
    reply = rng.choice(_GUESS_LINES[key])
    return {"ok": True, "type": "guess", "reply": reply, "guess": n, "tries": tries}


def handle_input(text, now=None, rng=None):
    """Consume the next utterance of an active rps/guess session, else None."""
    now = time.time() if now is None else now
    rng = rng or random
    with _LOCK:
        _expire_locked(now)
        stype = _SESSION["type"]
    if not stype:
        return None
    s = _compact(text)
    if not s:
        return None
    if _QUIT_RE.match(s):
        with _LOCK:
            secret = _SESSION.get("secret")
            _SESSION["type"] = None
        if stype == "guess" and secret:
            reply = rng.choice(_GUESS_LINES["quit"]).format(num=secret)
            return {"ok": True, "type": stype, "quit": True, "secret": secret, "reply": reply}
        else:
            reply = rng.choice(_RPS_LINES["quit"])
        return {"ok": True, "type": stype, "quit": True, "reply": reply}
    if stype == "rps":
        return _handle_rps(s, now, rng)
    if stype == "guess":
        return _handle_guess(s, now, rng)
    return None


def reset():
    """Clear any active session (tests / brain restart)."""
    with _LOCK:
        _SESSION.clear()
        _SESSION.update({"type": None, "ts": 0.0})
        _LAST_CONTENT["kind"] = None
        _rotary_last.clear()


def active():
    with _LOCK:
        return _SESSION["type"]
