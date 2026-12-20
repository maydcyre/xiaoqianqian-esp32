# -*- coding: utf-8 -*-
"""Special-song voice prompts (E1): custom reply / board screen / loop flag per song.

Other songs still trigger through brain.parse_song + find_song; only the entries
below get a bespoke line and extra effects. Matching is substring based on the
punctuation-stripped transcript so wake names ("千问千问，原神启动") and ASR
punctuation don't matter. Pure data + rules, no brain import (host-testable).
"""
import re

SPECIALS = [
    {
        "id": "genshin",
        "triggers": ("原神启动", "元神启动", "原神起动", "启动原神"),
        "song": "原神启动",
        "reply": "原神，启动！",
        "screen": "genshin",
        "loop": True,
    },
    {
        "id": "savior",
        "triggers": ("我是救世主", "我要当救世主", "我想当救世主", "我想做救世主", "我要做救世主"),
        "song": "我想当救世主",
        "reply": "是是是，救世主大人，本小姐这就给你放。",
    },
    {
        "id": "moon",
        "triggers": ("我想去月球", "我要去月球", "带我去月球", "想去月球", "想去月亮", "带我去月亮"),
        "song": "去月球",
        "reply": "行呀，月球就月球，抓稳了，本小姐带你飞。",
    },
    {
        "id": "free",
        "triggers": ("可以自由一点吗", "可以自由一点", "自由一点", "我想自由", "让我自由", "放我自由"),
        "song": "我想自由",
        "reply": "自由？哼，那就放你自由一回。",
    },
]

_PUNCT_RE = re.compile(r"[\s，。！？、；：,.!?;:~…\-—_\"'“”‘’《》「」()（）\[\]【】]+")


def normalize(text):
    return _PUNCT_RE.sub("", str(text or ""))


def match(text):
    """Return the SPECIALS entry matching a transcript, or None."""
    t = normalize(text)
    if not t:
        return None
    for spec in SPECIALS:
        for trig in spec["triggers"]:
            if trig in t:
                return spec
    return None
