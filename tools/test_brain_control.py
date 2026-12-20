# -*- coding: utf-8 -*-
import json, threading, time, urllib.request, urllib.error

BASE = "http://127.0.0.1:8000"


def post(path, text):
    req = urllib.request.Request(BASE + path, data=text.encode("utf-8"),
                                 headers={"Content-Type": "text/plain; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=20) as r:
        return r.read().decode("utf-8")


def show(tag, r):
    print("%-28s kind=%-12s action=%-10s reply=%r audios=%s queued=%s" % (
        tag, r.get("kind"), r.get("action"), r.get("reply"),
        [a.split("/")[-1][:18] for a in r.get("audios", [])], r.get("queued")))


show("control idle: 下一首", post("/control", "下一首"))
show("text: 别放了 (idle)", post("/text", "别放了"))
show("text:playing 别放了", post("/text?playing=1", "别放了"))
show("text: 换一首", post("/text?playing=1", "换一首"))
show("text: 大声点", post("/text?playing=1", "大声点"))
show("text: 小声点", post("/text?playing=1", "小声点"))
show("text: 太吵了", post("/text?playing=1", "太吵了"))
show("text: 先去睡觉", post("/text", "先去睡觉"))
show("text?mode=sleep 开灯", post("/text?mode=sleep", "开灯"))
show("text?mode=sleep 今天天气", post("/text?mode=sleep", "今天天气怎么样"))
show("text?mode=sleep 醒醒醒醒", post("/text?mode=sleep", "醒醒，醒醒"))
# simulate playing: open a song stream and hold it
st = json.loads(get("/status"))
print("status:", st)
song = post("/text", "随便放首歌")["audios"][0]
r = urllib.request.urlopen(BASE + song, timeout=10)
r.read(8192)
print("playing status:", json.loads(get("/status")).get("playing"))
show("control while playing 小声点", post("/control", "小声点"))
show("cmd poll 1", json.loads(get("/cmd")))
show("cmd poll 2", json.loads(get("/cmd")))
r.close()
time.sleep(0.5)
print("after close status:", json.loads(get("/status")))
html = get("/")
print("html ok:", "<title>小千千 · 千问大小姐</title>" in html, len(html))
