# -*- coding: utf-8 -*-
"""Host-side tests for server/games.py (E3 mini-games & bedtime content)."""
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server"))

import games


class FakeRNG:
    """Deterministic rng: fixed randint, choice returns the first element of `picks`."""

    def __init__(self, num=42, picks=None):
        self.num = num
        self.picks = list(picks or [])
        self.choice_calls = 0

    def randint(self, a, b):
        assert a <= self.num <= b
        return self.num

    def randrange(self, n):
        return 0

    def choice(self, seq):
        if self.picks:
            idx = self.picks[min(self.choice_calls, len(self.picks) - 1)]
        else:
            idx = 0
        self.choice_calls += 1
        return seq[idx % len(seq)]


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


def test_triggers():
    games.reset()
    for phrase, typ in (
        ("来玩猜拳", "rps"), ("石头剪刀布", "rps"), ("我们比划比划吧", "rps"),
        ("猜数字", "guess"), ("玩个猜数字游戏", "guess"), ("猜个数吧", "guess"),
        ("讲个睡前故事", "story"), ("给我讲个故事吧", "story"), ("哄我睡觉", "story"),
        ("讲个笑话", "joke"), ("来个冷笑话", "joke"),
    ):
        g = games.parse_trigger(phrase, now=1000, rng=FakeRNG())
        check(g is not None and g["ok"] and g["type"] == typ,
              "trigger %r -> %r" % (phrase, g))
        check(g["reply"], "empty reply for %r" % phrase)
    games.reset()
    for phrase in ("今天几号", "记一笔奶茶22块", "明天天气怎么样", "现在几点",
                   "我在吃饭", "不玩了", "石头"):
        check(games.parse_trigger(phrase, now=1000, rng=FakeRNG()) is None,
              "false trigger %r" % phrase)


def test_story_joke_rotation():
    games.reset()
    rng = random.Random(7)
    prev = None
    seen = set()
    for _ in range(30):
        g = games.parse_trigger("讲个睡前故事", now=1000, rng=rng)
        check(g["type"] == "story" and g["reply"] != prev, "story repeated")
        prev = g["reply"]
        seen.add(g["reply"])
    check(len(seen) == len(games._STORIES), "stories not rotating: %d" % len(seen))
    # 再讲一个 after a joke should give another joke
    g = games.parse_trigger("讲个笑话", now=1000, rng=rng)
    check(g["type"] == "joke", "joke trigger")
    g2 = games.parse_trigger("再讲一个", now=1000, rng=rng)
    check(g2["type"] == "joke" and g2["reply"] != g["reply"], "repeat should stay joke")
    games.reset()


def test_rps_flow():
    games.reset()
    g = games.parse_trigger("来玩猜拳", now=100, rng=FakeRNG())
    check(g["type"] == "rps" and games.active() == "rps", "rps start")
    check(games.handle_input("今天天气怎么样", now=101, rng=FakeRNG()) is None,
          "non-move should not be consumed")
    check(games.active() is None, "unrelated input clears session")

    games.parse_trigger("来玩猜拳", now=200, rng=FakeRNG())
    # CPU always plays 石头
    r = games.handle_input("我出剪刀吧", now=201, rng=FakeRNG())
    check(r["user_move"] == "剪刀" and r["cpu_move"] == "石头", "move parse")
    check(r["score"] == [0, 1] and "winner" not in r, "cpu round: %r" % r)
    r = games.handle_input("石头", now=202, rng=FakeRNG())
    check(r["score"] == [0, 1] and "winner" not in r, "draw keeps score: %r" % r)
    check("平局" in r["reply"], "draw wording: %r" % r["reply"])
    r = games.handle_input("出布", now=203, rng=FakeRNG())
    check(r["score"] == [1, 1] and "winner" not in r, "user round: %r" % r)
    r = games.handle_input("包袱", now=204, rng=FakeRNG())
    check(r["score"] == [2, 1] and r.get("winner") == "user", "user final: %r" % r)
    check(games.active() is None, "session ends at 2 wins")

    # quit mid-game
    games.parse_trigger("猜拳", now=300, rng=FakeRNG())
    r = games.handle_input("不玩了", now=301, rng=FakeRNG())
    check(r.get("quit") and r["type"] == "rps", "rps quit: %r" % r)
    check(games.active() is None, "quit clears session")
    games.reset()


def test_guess_flow():
    games.reset()
    g = games.parse_trigger("猜数字", now=100, rng=FakeRNG(num=42))
    check(g["type"] == "guess" and games.active() == "guess", "guess start")
    r = games.handle_input("120", now=101, rng=FakeRNG())
    check(r["tries"] == 0 and "1到100" in r["reply"], "range reject: %r" % r)
    r = games.handle_input("0", now=102, rng=FakeRNG())
    check(r["tries"] == 0 and "1到100" in r["reply"], "range reject 0: %r" % r)
    r = games.handle_input("40", now=103, rng=FakeRNG())
    check(r["tries"] == 1 and r["reply"] in games._GUESS_LINES["near_small"],
          "near_small: %r" % r)
    r = games.handle_input("我猜30", now=104, rng=FakeRNG())
    check(r["tries"] == 2 and r["reply"] in games._GUESS_LINES["small"],
          "small: %r" % r)
    r = games.handle_input("50", now=105, rng=FakeRNG())
    check(r["tries"] == 3 and r["reply"] in games._GUESS_LINES["big"],
          "big: %r" % r)
    r = games.handle_input("44", now=106, rng=FakeRNG())
    check(r["tries"] == 4 and r["reply"] in games._GUESS_LINES["near_big"],
          "near_big: %r" % r)
    r = games.handle_input("42吗", now=107, rng=FakeRNG())
    check(r.get("winner") == "user" and r["secret"] == 42 and r["tries"] == 5,
          "win: %r" % r)
    check(games.active() is None, "win clears session")

    # first-try win
    games.parse_trigger("猜数字", now=200, rng=FakeRNG(num=7))
    r = games.handle_input("7", now=201, rng=FakeRNG())
    check(r.get("winner") == "user" and r["tries"] == 1, "first win: %r" % r)
    check(r["reply"] in games._GUESS_LINES["win_first"], "win_first wording: %r" % r)

    # quit reveals the secret
    games.parse_trigger("猜数字", now=300, rng=FakeRNG(num=73))
    r = games.handle_input("不猜了", now=301, rng=FakeRNG())
    check(r.get("quit") and r.get("secret") == 73 and "73" in r["reply"],
          "quit reveal: %r" % r)
    check(games.active() is None, "quit clears guess")

    # non-number input drops the session quietly
    games.parse_trigger("猜数字", now=400, rng=FakeRNG(num=10))
    check(games.handle_input("讲个笑话", now=401, rng=FakeRNG()) is None,
          "non-number not consumed")
    check(games.active() is None, "non-number clears guess")
    games.reset()


def test_switch_and_expiry():
    games.reset()
    games.parse_trigger("猜数字", now=100, rng=FakeRNG(num=50))
    g = games.parse_trigger("猜拳", now=101, rng=FakeRNG())
    check(g["type"] == "rps" and games.active() == "rps", "trigger switches game")
    check(games.handle_input("石头", now=101 + 240 + 1, rng=FakeRNG()) is None,
          "expired session ignored")
    check(games.active() is None, "expiry clears session")
    check(games.handle_input("石头", now=100, rng=FakeRNG()) is None,
          "no active session -> None")
    # tell story while a game is active: content wins and ends session
    games.parse_trigger("猜拳", now=500, rng=FakeRNG())
    g = games.parse_trigger("讲个笑话", now=501, rng=FakeRNG())
    check(g["type"] == "joke" and games.active() is None, "story clears game")
    games.reset()


def test_brain_wiring():
    import brain
    check(brain.games is games, "brain imports games")
    check("常用互动" in brain.ASR_PROMPT, "ASR_PROMPT updated")
    check("常用互动" in brain._ASR_ECHO_MARKS, "echo marks updated")
    lines = []
    captured = {}

    def fake_add_tts(result, reply):
        result["reply"] = reply
        result["audios"] = ["/audio/fake.wav"]
        captured["reply"] = reply

    orig = brain.add_tts
    brain.add_tts = fake_add_tts
    try:
        games.reset()
        r = brain.process_text("来玩猜拳")
        check(r.get("kind") == "game" and r["game"]["type"] == "rps",
              "brain rps route: %r" % r)
        check(r.get("audios") == ["/audio/fake.wav"], "brain rps tts")
        lines.append(r)
        r = brain.process_text("石头")
        check(r.get("kind") == "game" and r["game"]["user_move"] == "石头",
              "brain rps move route: %r" % r)
        r = brain.process_text("讲个睡前故事")
        check(r.get("kind") == "game" and r["game"]["type"] == "story",
              "brain story route: %r" % r)
    finally:
        brain.add_tts = orig
        games.reset()


def main():
    tests = (test_triggers, test_story_joke_rotation, test_rps_flow, test_guess_flow,
             test_switch_and_expiry, test_brain_wiring)
    for fn in tests:
        fn()
        print("OK", fn.__name__)
    print("ALL OK (%d tests)" % len(tests))


if __name__ == "__main__":
    main()
