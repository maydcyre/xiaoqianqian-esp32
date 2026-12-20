# -*- coding: utf-8 -*-
"""Host-side tests for E1 song folder scanning + special song prompts."""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server"))

import brain
import settings
import song_specials


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


def touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")


class Sandbox:
    """Redirect settings.json + SONG_DIR to a temp tree, restoring afterwards."""

    def __init__(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="qxt-songs-"))
        self.def_dir = self.tmp / "mp3"
        self.def_dir.mkdir()
        self.extra = self.tmp / "music"
        self.extra.mkdir()
        self.extra2 = self.tmp / "music2"
        self.extra2.mkdir()
        self.orig_data = settings.DATA
        self.orig_song_dir = brain.SONG_DIR
        self.orig_tts = brain.tts_wav
        self.orig_song_wav = brain.song_wav
        settings.DATA = self.tmp / "settings.json"
        settings.DATA.write_text(json.dumps({"city": "唐山", "voice": "Cherry"}), encoding="utf-8")
        brain.SONG_DIR = self.def_dir
        brain.invalidate_song_cache()

    def restore(self):
        settings.DATA = self.orig_data
        brain.SONG_DIR = self.orig_song_dir
        brain.tts_wav = self.orig_tts
        brain.song_wav = self.orig_song_wav
        brain._last_song = None
        brain.invalidate_song_cache()
        shutil.rmtree(self.tmp, ignore_errors=True)


def stems():
    return [p.stem for p in brain.list_songs()]


def test_settings_music_dir(sb):
    check(settings.get_music_dir() == "", "default music_dir must be empty")
    check(settings.get_all().get("music_dir") == "", "get_all must include music_dir")
    settings.set_music_dir(str(sb.extra))
    check(settings.get_music_dir() == str(sb.extra), "set_music_dir")
    stored = json.loads(settings.DATA.read_text(encoding="utf-8"))
    check(stored.get("music_dir") == str(sb.extra), "persisted music_dir")
    check(stored.get("city") == "唐山", "other settings preserved")
    settings.set_music_dir("")
    check(settings.get_music_dir() == "", "clear music_dir")


def test_folder_scan(sb):
    touch(sb.def_dir / "a.mp3")
    touch(sb.def_dir / "notes.txt")
    touch(sb.def_dir / "sub" / "nested.mp3")         # default dir stays flat
    touch(sb.extra / "b.flac")
    touch(sb.extra / "c.WAV")
    touch(sb.extra / "readme.md")
    touch(sb.extra / "deep" / "d.ogg")
    touch(sb.extra / "deep" / "deeper" / "e.m4a")
    touch(sb.extra2 / "f.mp3")
    touch(sb.extra2 / "skip.txt")

    # default only
    settings.set_music_dir("")
    brain.invalidate_song_cache()
    check(stems() == ["a"], "default only: %r" % stems())

    # extra dir scanned recursively, default still included
    settings.set_music_dir(str(sb.extra))
    brain.invalidate_song_cache()
    check(sorted(stems()) == sorted(["a", "b", "c", "d", "e"]), "recursive scan: %r" % stems())
    check("nested" not in stems(), "default dir should not recurse")

    # duplicate / semicolon separated dirs dedup by resolved path
    settings.set_music_dir("%s;%s;%s" % (sb.extra, sb.extra, sb.extra2))
    brain.invalidate_song_cache()
    names = stems()
    check(len(names) == 6 and sorted(names) == sorted(["a", "b", "c", "d", "e", "f"]),
          "multi-dir dedup: %r" % names)

    # non-existent configured dir is ignored without crashing
    settings.set_music_dir(str(sb.tmp / "nope") + ";" + str(sb.extra))
    brain.invalidate_song_cache()
    check(sorted(stems()) == sorted(["a", "b", "c", "d", "e"]), "missing dir ignored: %r" % stems())

    # cache: new file invisible until TTL/invalidate; invalidate picks it up
    settings.set_music_dir(str(sb.extra))
    brain.invalidate_song_cache()
    stems()
    touch(sb.extra / "g.mp3")
    check("g" not in stems(), "cache should hide new file within TTL")
    brain.invalidate_song_cache()
    check("g" in stems(), "invalidate_song_cache should rescan")

    # _parse_music_dirs strips quotes / empty pieces
    check(brain._parse_music_dirs(' "%s" ; ; \'%s\' ' % (sb.extra, sb.extra2))
          == [str(sb.extra), str(sb.extra2)], "parse dirs")


def test_find_song(sb):
    touch(sb.def_dir / "如愿.mp3")
    touch(sb.extra / "红色高跟鞋.mp3")
    touch(sb.extra / "Take Me Hand.mp3")
    touch(sb.extra / "deep" / "去月球.mp3")
    settings.set_music_dir(str(sb.extra))
    brain.invalidate_song_cache()
    cases = [
        ("如愿", sb.def_dir / "如愿.mp3"),
        ("红色高跟鞋", sb.extra / "红色高跟鞋.mp3"),
        ("高跟鞋", sb.extra / "红色高跟鞋.mp3"),
        ("take me hand", sb.extra / "Take Me Hand.mp3"),
        ("TakeMeHand", sb.extra / "Take Me Hand.mp3"),
        ("去月球", sb.extra / "deep" / "去月球.mp3"),
    ]
    for q, want in cases:
        got = brain.find_song(q)
        check(got == want, "find_song(%r) -> %r" % (q, got))
    check(brain.find_song("完全不存在xyz") is None, "find_song miss should be None")


def test_specials_module():
    for phrase, sid in (
        ("千问千问，原神启动", "genshin"),
        ("原神，启动！", "genshin"),
        ("元神启动", "genshin"),
        ("千问千问，我是救世主", "savior"),
        ("我要当救世主", "savior"),
        ("千问千问，我想去月球", "moon"),
        ("带我去月球", "moon"),
        ("千问千问，可以自由一点吗", "free"),
        ("可以自由一点吗？", "free"),
        ("我想自由", "free"),
    ):
        sp = song_specials.match(phrase)
        check(sp is not None and sp["id"] == sid, "match %r -> %r" % (phrase, sp))
    for phrase in ("今天天气怎么样", "我想听如愿", "给我讲个笑话", "放首歌", "明天提醒我去月球",
                   "你好呀", ""):
        check(song_specials.match(phrase) is None, "false special %r" % phrase)
    g = song_specials.match("原神启动")
    check(g["song"] == "原神启动" and g["screen"] == "genshin" and g["loop"] is True,
          "genshin spec fields")
    for spec in song_specials.SPECIALS:
        check(spec["reply"] and spec["song"], "spec missing reply/song")


def test_brain_wiring(sb):
    for name in ("原神启动.mp3", "我想当救世主.mp3", "去月球.mp3", "我想自由.mp3", "如愿.mp3"):
        touch(sb.def_dir / name)
    settings.set_music_dir("")
    brain.invalidate_song_cache()
    brain.games.reset()
    brain.tts_wav = lambda text, timing=None: "tts_fake.wav"
    brain.song_wav = lambda path: "song_fake.wav"

    r = brain.process_text("千问千问，原神启动")
    check(r["kind"] == "song" and r["action"] == "play_song", "genshin kind/action: %r" % r)
    check(r["special"] == "genshin" and r["song"] == "原神启动", "genshin fields: %r" % r)
    check(r["screen"] == "genshin" and r.get("loop") == 1, "genshin screen/loop: %r" % r)
    check(r["reply"] == "原神，启动！", "genshin reply: %r" % r["reply"])
    check(r["audios"] == ["/audio/tts_fake.wav", "/audio/song_fake.wav"],
          "genshin audio order: %r" % r["audios"])

    for phrase, sid, song in (
        ("千问千问，我是救世主", "savior", "我想当救世主"),
        ("我要当救世主", "savior", "我想当救世主"),
        ("千问千问，我想去月球", "moon", "去月球"),
        ("千问千问，可以自由一点吗", "free", "我想自由"),
    ):
        r = brain.process_text(phrase)
        check(r["kind"] == "song" and r["action"] == "play_song" and r["special"] == sid,
              "%s: %r" % (sid, r))
        check(r["song"] == song and "screen" not in r and "loop" not in r,
              "%s song/screen: %r" % (sid, r))
        check(r["audios"] == ["/audio/tts_fake.wav", "/audio/song_fake.wav"],
              "%s audio order: %r" % (sid, r["audios"]))

    # normal song still goes through parse_song: no special reply audio, no loop/screen
    r = brain.process_text("我想听如愿")
    check(r["kind"] == "song" and r["action"] == "play_song" and r["song"] == "如愿",
          "normal song: %r" % r)
    check("special" not in r and "screen" not in r and "loop" not in r,
          "normal song must not carry special fields: %r" % r)
    check(r["reply"] == "给你放 如愿" and r["audios"] == ["/audio/song_fake.wav"],
          "normal song reply/audios: %r" % r)

    # special prompt whose file is missing -> song_missing fallback
    (sb.def_dir / "去月球.mp3").unlink()
    brain.invalidate_song_cache()
    r = brain.process_text("我想去月球")
    check(r["kind"] == "song_missing" and r["song_query"] == "去月球",
          "missing special song: %r" % r)
    check(len(r["audios"]) == 1 and not r.get("screen"), "missing special audio: %r" % r)

    # ASR prompt carries special phrases + song names come from the scan
    prompt = brain.asr_prompt()
    check("常用口令：原神启动、我是救世主、我想去月球、可以自由一点吗。" in prompt, "asr prompt hints")
    check("请用简体中文转写。歌名：" in prompt and "原神启动" in prompt, "asr prompt songs")
    check("常用口令" in brain._ASR_ECHO_MARKS, "echo mark")
    check("原神启动" in prompt and all(x in prompt for x in ("我想听某首歌", "歌名：")), "prompt shape")

    # voice stop phrases must never be misparsed as a song request
    for phrase in ("stop不要放歌了不要放歌了不要放歌了", "不要放歌了", "能不能别放歌了",
                   "别再放了", "我不想听歌了", "怎么还在放歌", "把音乐停了"):
        r = brain.process_text(phrase, playing=True)
        check(r["kind"] == "control" and r["action"] == "stop_song",
              "stop phrase %r: %r" % (phrase, r))
    check(brain.parse_song("不要放歌了") is None, "parse_song rejects stop phrases")
    for phrase in ("放首歌", "随便放首歌", "我想听如愿", "下一首"):
        r = brain.process_text(phrase, playing=True)
        check(r["kind"] == "song" and r["action"] == "play_song",
              "song phrase not stolen by stop: %r -> %r" % (phrase, r))


def main():
    sb = Sandbox()
    try:
        test_settings_music_dir(sb)
        test_folder_scan(sb)
        test_find_song(sb)
        test_specials_module()
        test_brain_wiring(sb)
        print("ALL OK (5 tests)")
    finally:
        sb.restore()


if __name__ == "__main__":
    main()
