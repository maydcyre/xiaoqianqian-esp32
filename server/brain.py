# -*- coding: utf-8 -*-
"""PC-side brain for the ESP32-S3 voice companion.

Flow:  board POST /voice (WAV)  ->  faster-whisper ASR  ->  skill routing
       (lamp on/off, play song, chat)  ->  Qwen API with persona prompt  ->
       edge-tts -> 16k mono WAV  ->  JSON {action, audios:[...]} to board.

Endpoints:
  GET  /                  website (server/web/index.html)
  GET  /web/<file>        website assets (also served at /<file>, e.g. /app.js)
  GET  /status            JSON status (board online/sleeping/lamp/vol/playing/songs/mood/city/weather/voice)
  GET  /history           shared chat history (last 10 messages)
  GET  /ledger/summary    today/month totals, per-category month totals + all entries (newest first)
  POST /ledger/add        add ledger entry JSON {"item": "奶茶", "amount": 18}
  POST /ledger/delete     delete ledger entry JSON {"ts": 123.45}
  GET  /reminders         care/timer tasks (久坐送奶茶 / 下班拦截 / daily / interval / once / pomodoro)
  POST /reminders/add     {"kind": "once|daily|interval|pomodoro", ...}
  POST /reminders/update  {"id": "...", "enabled": false, ...}
  POST /reminders/delete  {"id": "..."} (custom tasks only)
  POST /reminders/dismiss {"id": "..."} (snooze / dismiss today's offwork nag)
  POST /reminders/fire    {"id": "..."} speak that task on the board right now
  POST /reminders/push    {"text": "...", "screen": "tea|angry"} speak literal text on the board now
  GET  /memory            long-term memories about the user (pref/date/routine/fact)
  POST /memory/add        {"kind": "pref|date|routine|fact", "text": "..."}
  POST /memory/update     {"id": 1, "kind": "...", "text": "..."}
  POST /memory/delete     {"id": 1}
  POST /memory/clear      forget all memories
  GET  /settings          persisted settings (weather city, tts voice) + available voices
  POST /settings          update settings JSON {"city": "保定", "voice": "Cherry"}
  GET  /persona           current persona prompt text (+ default)
  POST /persona           save persona JSON {"text": "..."} or {"reset": true}
  GET  /hello             board registration / connectivity check
  GET  /cmd               board polls queued results (idle loop + song pauses) + screen widgets
  POST /voice             WAV bytes (?playing=1 while a song plays, ?mode=sleep while asleep)
  POST /voice/stream      chunked raw PCM (16k mono s16le) streamed while the board records;
                          brain starts ASR as soon as the trailing silence begins
  POST /text              JSON {"text": "..."} (debug without audio)
  POST /web/send          website chat/command, shares the brain and pushes to the board
  POST /control           alias of /web/send
  POST /volume            set volume JSON {"vol": 0-100} (rounded down to 5; website/voice step 10)
  POST /reset             clear chat history
  GET  /audio/<name>.wav  serve cached WAV from server/cache/
"""
import asyncio
import hashlib
import json
import math
import os
import queue
import random
import re
import shutil
import socket
import struct
import subprocess
import threading
import time
from array import array
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import requests

import anniversary
import clock_qa
import games
import ledger
import memory
import model_profiles
import mood
import nav
import reminders
import settings
import song_specials
import travel
import weather
import websearch
import widgets
from netutil import broadcast_targets, local_ip

try:
    import zhconv
except Exception:
    zhconv = None

# Reuse TLS connections (DNS+TCP+TLS to DashScope costs ~1.5s per fresh connection)
HTTP = requests.Session()


def to_simplified(s):
    if zhconv and s:
        try:
            return zhconv.convert(s, "zh-cn")
        except Exception:
            pass
    return s

SERVER_DIR = Path(__file__).resolve().parent
ROOT = SERVER_DIR.parent
DATA_DIR = Path(os.environ.get("QIANQIAN_DATA_DIR") or SERVER_DIR)
CACHE = DATA_DIR / "cache"
CACHE.mkdir(parents=True, exist_ok=True)
WEB_DIR = SERVER_DIR / "web"
SONG_DIR = ROOT / "qwDXJ" / "mp3"
SONG_EXTS = {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".wma"}


def load_env():
    if os.environ.get("QIANQIAN_NO_ENVFILE") == "1":
        return
    env = SERVER_DIR / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env()

API_KEY = os.environ.get("DASHSCOPE_API_KEY", "").strip()
QWEN_URL = os.environ.get(
    "QWEN_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions")
QWEN_MODEL = os.environ.get("QWEN_MODEL", "qwen-plus-character")
ALIYUN_DS_URL = (os.environ.get("ALIYUN_DS_URL")
                 or QWEN_URL.split("/compatible-mode")[0].rstrip("/") + "/api/v1")
TTS_MODEL = os.environ.get("TTS_MODEL", "qwen3-tts-flash")
TTS_VOICE = os.environ.get("TTS_VOICE", "Cherry")
TTS_VOICES = ("Cherry", "Serena", "Ethan", "Chelsie", "Dylan", "Jada", "Sunny")
TTS_RATE = os.environ.get("TTS_RATE", "+0%")


def tts_voice():
    v = settings.get_all().get("voice", "")
    return v if v in TTS_VOICES else TTS_VOICE


def chat_config():
    """Active chat model: default model profile, else legacy DashScope env/account key."""
    try:
        p = model_profiles.active(str(DATA_DIR))
    except Exception:
        p = None
    if p:
        return p["api_key"], p["endpoint"], p["model"], p.get("name") or "", p.get("provider") or ""
    if API_KEY:
        return API_KEY, QWEN_URL, QWEN_MODEL, "", "dashscope"
    return "", QWEN_URL, QWEN_MODEL, "", ""


def chat_info():
    key, _url, model, name, provider = chat_config()
    return {"chat_ready": bool(key), "chat_model": model,
            "chat_profile": name, "chat_provider": provider}
WHISPER_MODEL_NAME = os.environ.get("WHISPER_MODEL", "small")
PORT = int(os.environ.get("BRAIN_PORT", "8000"))
UDP_PORT = int(os.environ.get("BRAIN_UDP_PORT", "8002"))
BRAIN_HOST = os.environ.get("BRAIN_HOST", "0.0.0.0").strip() or "0.0.0.0"

FFMPEG = shutil.which("ffmpeg") or "ffmpeg"

DEFAULT_PERSONA = (
    "你是一位傲娇的大小姐，嘴硬心软，喜欢用“哼”“笨蛋”之类的话掩饰关心。"
    "你的回答会被语音朗读出来，所以必须遵守："
    "每次只回答一到两句短句，总共不超过40个字；"
    "不要使用表情符号、颜文字、括号里的动作描写、Markdown、列表或编号；"
    "用口语化的中文。"
    "当用户让你做你做不到的事（比如装手、拿东西、开灯以外的家电）时，"
    "用大小姐的口吻傲娇地找借口拒绝，例如“本小姐现在还没装手呢，才不帮你拿”。"
)

CANNED = {
    "lamp_on": ["哼，灯开好了，用户。可别指望本小姐每次都这么听话。",
                "灯亮啦，看在你求我的份上。",
                "开好了开好了，哼，这点小事也来麻烦本小姐。",
                "灯已经亮了，用户，满意了吧？",
                "本小姐出马，灯当然一下就亮啦。",
                "真是的，灯给你开好了，下次自己动手嘛。"],
    "lamp_off": ["灯关掉啦，用户，黑漆漆的也不许怕哦。",
                 "好啦好啦，灯关了。",
                 "关了关了，哼，本小姐可比你细心多了。",
                 "灯已经灭了，用户，早点休息吧。",
                 "真是的，说关就关，一点情调都没有。",
                 "灭灯完毕，别在黑暗里撞到桌角哦。"],
    "fallback": ["哼，本小姐现在有点走神，等会儿再说吧。", "喂，你刚才说什么？本小姐没听清。"],
    "no_song": ["歌单里一首歌都没有呢，你让本小姐放空气吗？"],
    "song_missing": ["没找到这首歌呢，哼，是你记错名字了吧。"],
    "empty": ["喂？你倒是说句话呀。", "本小姐在听呢，说话。"],
    "sleep": ["好，本小姐先去休息了，用户你也早点睡。",
              "唔，正好困了，别吵本小姐哦。",
              "知道啦，先睡一会儿，有事再叫醒我。"],
    "wake": ["哼，醒了醒了，用户你叫本小姐干嘛呀？",
             "唔，谁呀，本小姐还没睡够呢。",
             "醒着呢醒着呢，真是的，这么早就来吵人。"],
    "stop": ["好嘛好嘛，不放了，安静点。",
             "行行行，本小姐闭嘴就是了。",
             "停啦停啦，耳朵终于清静了。"],
    "vol_up": ["好好好，大声一点，耳朵震坏了可别找本小姐。", "声音调大啦，用户真有精神。"],
    "vol_down": ["小声点就小声点嘛，哼。", "好好，本小姐小点声。"],
    "vol_max": ["已经最大声啦，再大就要吵到邻居了。"],
    "vol_min": ["已经最小声啦，再小本小姐就只剩气声了。"],
    "not_playing": ["现在又没在放歌呢，哼。"],
}


def load_persona():
    p = DATA_DIR / "persona.txt"
    if p.exists():
        text = p.read_text(encoding="utf-8").strip()
        if text:
            return text
    return DEFAULT_PERSONA


PERSONA = load_persona()
_persona_lock = threading.Lock()


def save_persona(text):
    global PERSONA
    text = (text or "").strip()
    if not text:
        raise ValueError("人设不能为空")
    if len(text) > 8000:
        text = text[:8000]
    p = DATA_DIR / "persona.txt"
    tmp = p.with_name(p.name + ".tmp")
    with _persona_lock:
        try:
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(p)
        except OSError:
            p.write_text(text, encoding="utf-8")
            try:
                tmp.unlink()
            except OSError:
                pass
        PERSONA = text
    return text


def clean_for_tts(s, limit=120):
    s = re.sub(r"[\r\n]+", " ", s)
    s = re.sub(r"[\*#`>_~|]", "", s)
    s = re.sub(r"（[^）]*）|\([^)]*\)|【[^】]*】|\[[^\]]*\]", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit]


# ---------------------------------------------------------------- ASR
_asr_lock = threading.Lock()
_whisper = None
_asr_device = ""
_asr_force_cpu = False
_asr_hedge_broken = False
_asr_dll_dirs = []


def _asr_add_cuda_dlls():
    """Expose pip-installed NVIDIA runtime DLLs (cublas/cudnn) to CTranslate2."""
    if _asr_dll_dirs:
        return True
    try:
        import sysconfig
        base = Path(sysconfig.get_paths()["purelib"]) / "nvidia"
        dirs = [base / n / "bin" for n in ("cublas", "cudnn", "cuda_nvrtc")]
        dirs = [d for d in dirs if d.is_dir()]
        if not dirs:
            return False
        for d in dirs:
            try:
                _asr_dll_dirs.append(os.add_dll_directory(str(d)))
            except (AttributeError, OSError):
                pass
            os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")
        return True
    except Exception as e:
        print("[asr] cuda dll setup fail: %r" % (e,), flush=True)
        return False


def _load_whisper_model(device, compute_type):
    from faster_whisper import WhisperModel
    try:
        return WhisperModel(WHISPER_MODEL_NAME, device=device, compute_type=compute_type,
                            local_files_only=True)
    except ValueError:
        # not in the local HF cache yet -> allow a one-off download
        return WhisperModel(WHISPER_MODEL_NAME, device=device, compute_type=compute_type)


def get_whisper():
    global _whisper, _asr_device
    with _asr_lock:
        if _whisper is None:
            if ASR_DEVICE in ("auto", "cuda") and not _asr_force_cpu and _asr_add_cuda_dlls():
                try:
                    t = time.time()
                    print("[asr] loading whisper %s on cuda/float16 ..." % WHISPER_MODEL_NAME, flush=True)
                    _whisper = _load_whisper_model("cuda", "float16")
                    _asr_device = "cuda"
                    print("[asr] whisper ready on cuda/float16 in %.1fs" % (time.time() - t), flush=True)
                except Exception as e:
                    print("[asr] cuda load fail, fallback cpu: %r" % (e,), flush=True)
                    _whisper = None
            if _whisper is None:
                t = time.time()
                print("[asr] loading whisper %s on cpu/int8 ..." % WHISPER_MODEL_NAME, flush=True)
                _whisper = _load_whisper_model("cpu", "int8")
                _asr_device = "cpu"
                print("[asr] whisper ready on cpu/int8 in %.1fs" % (time.time() - t), flush=True)
    return _whisper


def _force_cpu_whisper():
    global _whisper, _asr_device, _asr_force_cpu
    with _asr_lock:
        _asr_force_cpu = True
        _whisper = None
        _asr_device = ""


def _disable_hedge():
    global _asr_hedge_broken
    if not _asr_hedge_broken:
        _asr_hedge_broken = True
        print("[asr] local hedge disabled after error", flush=True)


def read_wav_16k_mono(path):
    """Decode 16-bit PCM WAV to float32 mono array (avoids PyAV version issues)."""
    import wave
    import numpy as np
    with wave.open(str(path), "rb") as w:
        ch = w.getnchannels()
        sw = w.getsampwidth()
        sr = w.getframerate()
        raw = w.readframes(w.getnframes())
    if sw != 2:
        raise ValueError("expect 16-bit PCM wav, got sampwidth=%d" % sw)
    audio = np.frombuffer(raw, dtype="<i2").astype("float32") / 32768.0
    if ch > 1:
        audio = audio.reshape(-1, ch).mean(axis=1)
    if sr != 16000:
        raise ValueError("expect 16000 Hz wav, got %d" % sr)
    return audio


ASR_MODE = os.environ.get("ASR_MODE", "cloud")          # cloud | local
ASR_CLOUD_MODEL = os.environ.get("ASR_MODEL", "qwen3-asr-flash")
ASR_DEVICE = os.environ.get("ASR_DEVICE", "auto").lower()   # auto | cuda | cpu
ASR_HEDGE_MS = int(os.environ.get("ASR_HEDGE_MS", "800"))   # cloud mode: local GPU answers if cloud is slower
ASR_WAKE_MS = int(os.environ.get("ASR_WAKE_MS", "2200"))    # sleeping: wait this long for the other engine to catch a wake word
ASR_BEAM = int(os.environ.get("ASR_BEAM", "1"))
ASR_CLOUD_TIMEOUT = float(os.environ.get("ASR_CLOUD_TIMEOUT", "6"))  # cap hung hotspot connections
ASR_PROMPT = ("以下是普通话日常对话，常用指令：开灯、关灯、放首歌、随便放首歌、"
              "我想听某首歌。常用记账：记一笔、奶茶22块、午饭花了35、查账。"
              "常用天气：明天天气怎么样、要带伞吗、城市改成保定。"
              "常用提醒：十分钟后提醒我喝水、开始番茄钟、结束番茄钟、取消所有提醒、我的提醒有哪些。"
              "常用日程：每天八点提醒我吃药、每隔一小时提醒我喝水、明天早上九点提醒我开会、二月十二号提醒我生日。"
              "常用记忆：记住我喜欢喝冰美式、记住我生日是五月二十号、你记得我什么、忘掉。"
              "常用时间：今天几号、今天星期几、现在几点。"
              "常用出行：我想去旅游、我在哪个地区、我现在在保定。"
              "常用出行：从家到公司怎么走、从唐山到北京开车多久、从学校到火车站坐公交。"
              "常用唤醒：醒醒、小千千、千千、醒一醒、快醒醒、起床、起床啦、别睡了、起来了。"
              "常用联网：今天有什么新闻、贵州茅台股价、今天大盘怎么样、帮我搜一下马斯克是谁。"
              "常用互动：来玩猜拳、猜数字、讲个睡前故事、讲个笑话、不玩了。"
              "常用播放：别放了、不要放歌了、停止播放、下一首、换一首、大声点、小声点。"
              "常用口令：原神启动、我是救世主、我想去月球、可以自由一点吗。"
              "请用简体中文转写。")
_ASR_ECHO_MARKS = ("以下是普通话日常对话", "常用指令", "常用记账", "常用天气", "常用提醒", "常用日程",
                   "常用记忆", "常用时间", "常用出行", "常用唤醒", "常用联网", "常用互动", "常用播放",
                   "常用口令", "开灯、关灯、放首歌", "请用简体中文", "歌名：")


def asr_prompt():
    songs = list_songs()
    stems = [p.stem for p in songs[:60]]
    if not stems:
        return ASR_PROMPT
    tail = "等" if len(songs) > 60 else ""
    return ASR_PROMPT + "歌名：" + "、".join(stems) + tail + "。"


def clean_asr_text(txt):
    txt = to_simplified((txt or "").strip())
    txt = txt.strip(" ，。！？、；：,.!?;:…")
    return txt if len(txt) >= 1 else ""


def transcribe_cloud(path):
    import base64
    b64 = "data:audio/wav;base64," + base64.b64encode(Path(path).read_bytes()).decode()
    payload = {"model": ASR_CLOUD_MODEL, "messages": [{"role": "user", "content": [
        {"type": "input_audio", "input_audio": {"data": b64, "format": "wav"}}]}]}
    r = HTTP.post(QWEN_URL,
                  headers={"Authorization": "Bearer " + API_KEY,
                           "Content-Type": "application/json"},
                  json=payload, timeout=ASR_CLOUD_TIMEOUT)
    r.raise_for_status()
    txt = r.json()["choices"][0]["message"]["content"] or ""
    if isinstance(txt, list):
        txt = "".join(x.get("text", "") for x in txt if isinstance(x, dict))
    return clean_asr_text(txt)


def transcribe_local(path):
    model = get_whisper()
    audio = read_wav_16k_mono(path)
    prompt = asr_prompt()
    for attempt in (0, 1):
        try:
            with _asr_lock:
                segs, _info = model.transcribe(
                    audio, language="zh", beam_size=ASR_BEAM,
                    initial_prompt=prompt,
                    vad_filter=False, condition_on_previous_text=False)
                txt = to_simplified("".join(s.text for s in segs).strip())
            break
        except Exception as e:
            if attempt == 0 and _asr_device == "cuda":
                print("[asr] cuda transcribe fail, switch to cpu: %r" % (e,), flush=True)
                _disable_hedge()
                _force_cpu_whisper()
                model = get_whisper()
                continue
            raise
    # Whisper sometimes echoes the initial_prompt when the clip is noise. Only
    # strip prompt fragments when the output really looks like such an echo;
    # otherwise genuine commands ("明天天气怎么样", "记住我喜欢喝冰美式") get wiped.
    if any(m in txt for m in _ASR_ECHO_MARKS):
        for junk in ("以下是普通话日常对话", "常用指令", "开灯、关灯、放首歌、随便放首歌、我想听某首歌",
                     "常用记账：记一笔、奶茶22块、午饭花了35、查账。", "常用记账", "奶茶22块",
                     "午饭花了35", "常用天气：明天天气怎么样、要带伞吗、城市改成保定。",
                     "常用天气", "明天天气怎么样", "要带伞吗", "城市改成保定",
                     "常用提醒：十分钟后提醒我喝水、开始番茄钟、结束番茄钟、取消所有提醒、我的提醒有哪些。",
                     "常用提醒", "十分钟后提醒我喝水", "开始番茄钟", "结束番茄钟",
                     "取消所有提醒", "我的提醒有哪些",
                     "常用日程：每天八点提醒我吃药、每隔一小时提醒我喝水、明天早上九点提醒我开会、二月十二号提醒我生日。",
                     "常用日程", "每天八点提醒我吃药", "每隔一小时提醒我喝水",
                     "明天早上九点提醒我开会", "二月十二号提醒我生日",
                     "常用记忆：记住我喜欢喝冰美式、记住我生日是五月二十号、你记得我什么、忘掉。",
                     "常用记忆", "记住我喜欢喝冰美式", "记住我生日是五月二十号", "你记得我什么", "忘掉",
                     "常用时间：今天几号、今天星期几、现在几点。", "常用时间", "今天几号", "今天星期几", "现在几点",
                     "常用出行：我想去旅游、我在哪个地区、我现在在保定。", "常用出行",
                     "我想去旅游", "我在哪个地区", "我现在在保定",
                     "常用出行：从家到公司怎么走、从唐山到北京开车多久、从学校到火车站坐公交。",
                     "从家到公司怎么走", "从唐山到北京开车多久", "从学校到火车站坐公交",
                     "常用唤醒：醒醒、小千千、千千、醒一醒、快醒醒、起床、起床啦、别睡了、起来了。",
                     "常用唤醒", "起床啦", "别睡了", "醒一醒", "快醒醒",
                     "常用联网：今天有什么新闻、贵州茅台股价、今天大盘怎么样、帮我搜一下马斯克是谁。",
                     "常用联网", "今天大盘怎么样", "帮我搜一下马斯克是谁",
                     "常用互动：来玩猜拳、猜数字、讲个睡前故事、讲个笑话、不玩了。",
                     "常用互动", "来玩猜拳", "猜数字", "讲个睡前故事", "讲个笑话", "不玩了",
                     "常用播放：别放了、不要放歌了、停止播放、下一首、换一首、大声点、小声点。",
                     "常用播放", "不要放歌了", "别放了",
                     "常用口令：原神启动、我是救世主、我想去月球、可以自由一点吗。",
                     "常用口令", "原神启动", "我是救世主", "我想去月球", "可以自由一点吗",
                     "请用简体中文转写", "请用简体中文", "简体中文转写"):
            txt = txt.replace(junk, "")
        txt = re.sub(r"歌名：[^。]*。?", "", txt)
    return clean_asr_text(txt)


def _ms(t0):
    return int((time.time() - t0) * 1000)


def _asr_run(name, fn, path, q):
    t = time.time()
    try:
        q.put((name, fn(path), None, _ms(t)))
    except Exception as e:
        q.put((name, None, e, _ms(t)))


def _asr_cloud_then_local(path):
    """Cloud first (one retry on ConnectionError), then local fallback."""
    t = time.time()
    try:
        return transcribe_cloud(path), "cloud"
    except Exception as e:
        print("[asr] cloud fail after %dms: %r" % (_ms(t), e), flush=True)
        if isinstance(e, requests.exceptions.ConnectionError):
            time.sleep(0.4)
            t2 = time.time()
            try:
                return transcribe_cloud(path), "cloud_retry"
            except Exception as e2:
                print("[asr] cloud retry fail after %dms, fallback local: %r"
                      % (_ms(t2), e2), flush=True)
        else:
            print("[asr] fallback local", flush=True)
    return transcribe_local(path), "local"


def _can_hedge():
    return (ASR_HEDGE_MS > 0 and _whisper is not None and _asr_device == "cuda"
            and not _asr_hedge_broken)


WAKE_NAMES = ("小千千", "小千", "千千", "小倩倩", "小倩", "倩倩", "小浅浅", "浅浅",
              "小芊芊", "芊芊", "小钱钱", "钱钱", "小签签", "签签", "小前前", "前前",
              "小谦谦", "谦谦", "小茜茜", "茜茜", "晓千千", "肖千千", "筱千千", "小小千",
              "小纤纤", "纤纤", "小迁迁", "迁迁", "小牵牵", "牵牵", "小仟仟", "仟仟",
              "小阡阡", "阡阡", "千儿", "小千儿", "小千宝", "小千酱", "笑千千", "萧千千",
              "小茜", "茜茜", "小浅", "浅浅")
WAKE_FUZZY_SHORT = ("星星", "新新", "兴兴", "欣欣", "芯芯", "心心", "小星星", "小新新",
                    "千千", "醒醒", "倩倩", "浅浅", "芊芊")
WAKE_EXACT_SHORT = ("在吗", "在不在", "喂", "喂喂")
_WAKE_STRONG_RE = re.compile(
    r"醒一醒|醒醒吧|醒醒啊|醒醒|快醒|该醒|醒来|醒啦|醒了没|醒没醒|醒着吗|醒了吗|"
    r"别睡啦|别睡了|别睡|不睡啦|不睡|起床啦|起床了|快起床|起床|起来了|起来啦|起来吧|"
    r"快起来|该起了|起吧")


def is_wake_text(text):
    """True when a transcript looks like the user calling 小千千 while she sleeps."""
    c = re.sub(r"[\s，。！？!?、,.…~～\"'“”‘’]+", "", to_simplified(text or ""))
    if not c:
        return False
    if any(n in c for n in WAKE_NAMES):
        return True
    body = c.replace("提醒", "")
    if _WAKE_STRONG_RE.search(body):
        return True
    if "醒" in body and len(body) <= 6:
        return True
    if len(c) <= 5 and any(k in c for k in WAKE_FUZZY_SHORT):
        return True
    return c in WAKE_EXACT_SHORT


def _transcribe_wake(path):
    """Sleep-mode ASR: let cloud and local race and keep whichever hears a wake word."""
    if ASR_MODE == "local" or not API_KEY:
        return transcribe_local(path), "local"
    if not _can_hedge():
        try:
            out = transcribe_cloud(path)
        except Exception as e:
            print("[asr] wake cloud fail: %r" % (e,), flush=True)
            out = ""
        if is_wake_text(out):
            return out, "cloud_wake"
        try:
            loc = transcribe_local(path)
        except Exception as e:
            print("[asr] wake local fail: %r" % (e,), flush=True)
            loc = ""
        if is_wake_text(loc):
            return loc, "local_wake"
        return (out or loc), ("local" if not out and loc else "cloud")

    q = queue.Queue()
    threading.Thread(target=_asr_run, args=("cloud", transcribe_cloud, path, q), daemon=True).start()
    threading.Thread(target=_asr_run, args=("local", transcribe_local, path, q), daemon=True).start()
    deadline = time.time() + ASR_WAKE_MS / 1000.0
    res = {"cloud": None, "local": None}
    while res["cloud"] is None or res["local"] is None:
        for name in ("cloud", "local"):
            if res[name] and is_wake_text(res[name]):
                return res[name], name + "_wake"
        if time.time() >= deadline:
            break
        try:
            name, out, err, ms = q.get(timeout=0.05)
        except queue.Empty:
            continue
        if err is not None:
            print("[asr] wake %s fail after %dms: %r" % (name, ms, err), flush=True)
            if name == "local":
                _disable_hedge()
            res[name] = ""
            continue
        res[name] = out or ""
        print("[asr] wake %s %dms -> %r" % (name, ms, res[name]), flush=True)
        if res[name] and is_wake_text(res[name]):
            return res[name], name + "_wake"
    cloud_out = res["cloud"] or ""
    local_out = res["local"] or ""
    if cloud_out:
        chosen, src = cloud_out, "cloud"
    elif local_out:
        chosen, src = local_out, "local"
    else:
        chosen, src = "", "cloud_empty"
    print("[asr] wake cloud=%r local=%r -> %r (%s)" % (cloud_out, local_out, chosen, src), flush=True)
    return chosen, src


def transcribe_wav(path, timing=None, wake=False):
    timing = timing if timing is not None else {}
    t_all = time.time()

    def done(out, src):
        timing["asr"] = _ms(t_all)
        timing["asr_src"] = src
        if _asr_device:
            timing["asr_dev"] = _asr_device if src.startswith("local") else "cloud"
        return out

    if wake:
        out, src = _transcribe_wake(path)
        return done(out, src)

    if ASR_MODE == "local" or not API_KEY:
        return done(transcribe_local(path), "local")

    if not _can_hedge():
        out, src = _asr_cloud_then_local(path)
        return done(out, src)

    # Hedged: cloud and the warm local GPU model run together. Cloud wins if it
    # answers within ASR_HEDGE_MS; otherwise the local result is returned at once.
    q = queue.Queue()
    threading.Thread(target=_asr_run, args=("cloud", transcribe_cloud, path, q), daemon=True).start()
    threading.Thread(target=_asr_run, args=("local", transcribe_local, path, q), daemon=True).start()
    deadline = time.time() + ASR_HEDGE_MS / 1000.0
    cloud_err = None
    local_state = "pending"     # pending | ok | empty | err
    local_out = ""
    while True:
        if time.time() >= deadline and local_state in ("ok", "empty"):
            # Never hang on a slow cloud when the local model already answered (even
            # with empty text): previously an empty local result waited the full
            # cloud timeout (19s observed on a hung hotspot connection).
            if local_state == "ok":
                return done(local_out, "local_fast")
            return done("", "local_empty")
        if cloud_err is not None and local_state in ("ok", "empty"):
            return done(local_out if local_state == "ok" else "", "local_fallback")
        try:
            name, out, err, ms = q.get(timeout=0.05)
        except queue.Empty:
            continue
        if name == "cloud":
            if err is None:
                return done(out, "cloud")
            cloud_err = err
            print("[asr] cloud fail after %dms: %r" % (ms, err), flush=True)
            if local_state == "err":
                out, src = _asr_cloud_then_local(path)
                return done(out, src)
        else:
            if err is not None:
                local_state = "err"
                print("[asr] hedge local fail after %dms: %r" % (ms, err), flush=True)
                _disable_hedge()
                if cloud_err is not None:
                    out, src = _asr_cloud_then_local(path)
                    return done(out, src)
                continue
            local_out = out or ""
            local_state = "ok" if local_out else "empty"
            if cloud_err is not None:
                return done(local_out if local_state == "ok" else "", "local_fallback")
            if time.time() >= deadline:
                if local_state == "ok":
                    return done(local_out, "local_fast")
                return done("", "local_empty")


# ---------------------------------------------------------------- TTS
# Per-text locks (not one global lock) so different sentences can be
# synthesised/downloaded/ffmpegged in parallel without serialising each other.
_tts_locks_guard = threading.Lock()
_tts_locks = {}


def _tts_lock_for(key):
    with _tts_locks_guard:
        lk = _tts_locks.get(key)
        if lk is None:
            lk = threading.Lock()
            _tts_locks[key] = lk
        return lk


def _tts_wav_path(text):
    # "p400": v2 cache key, audio is rendered with 400 ms trailing silence
    key = hashlib.md5((TTS_MODEL + "|" + tts_voice() + "|p400|" + text).encode("utf-8")).hexdigest()[:16]
    return CACHE / ("tts_%s.wav" % key)


def _parse_raw_wav(raw):
    """Parse PCM WAV whose RIFF/data sizes may be streaming placeholders."""
    if len(raw) < 12 or raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise ValueError("not RIFF/WAVE")
    i = 12
    fmt = None
    data_off = None
    while i + 8 <= len(raw):
        cid = raw[i:i + 4]
        csz = int.from_bytes(raw[i + 4:i + 8], "little")
        body = i + 8
        if cid == b"fmt ":
            f = raw[body:body + csz]
            fmt = {
                "tag": int.from_bytes(f[0:2], "little"),
                "ch": int.from_bytes(f[2:4], "little"),
                "rate": int.from_bytes(f[4:8], "little"),
                "bits": int.from_bytes(f[14:16], "little"),
            }
            i = body + csz + (csz & 1)
        elif cid == b"data":
            data_off = body
            break
        else:
            i = body + csz + (csz & 1)
    if fmt is None or data_off is None:
        raise ValueError("missing fmt/data chunk")
    if fmt["tag"] != 1 or fmt["ch"] != 1 or fmt["bits"] != 16:
        raise ValueError("unsupported wav fmt %r" % (fmt,))
    pcm = raw[data_off:]
    pcm = pcm[:len(pcm) & ~1]
    return fmt["rate"], pcm


def _resample_pcm16(pcm, in_rate, out_rate):
    if in_rate == out_rate:
        return pcm
    src = array("h")
    src.frombytes(pcm)
    n = len(src)
    if n == 0:
        return b""
    out_n = int(n * out_rate / in_rate)
    out = array("h", [0] * out_n)
    step = in_rate / out_rate
    for i in range(out_n):
        pos = i * step
        j = int(pos)
        frac = pos - j
        a = src[j]
        b = src[j + 1] if j + 1 < n else a
        out[i] = int(a + (b - a) * frac)
    return out.tobytes()


def _tts_convert_pure(src, wav, pad_ms=400):
    """ffmpeg-free TTS conversion: raw qwen wav -> 16k mono s16 + trailing silence."""
    import wave
    rate, pcm = _parse_raw_wav(src.read_bytes())
    if rate <= 0:
        raise ValueError("bad sample rate")
    pcm16 = _resample_pcm16(pcm, rate, 16000)
    silence = b"\x00\x00" * (16000 * pad_ms // 1000)
    tmp = wav.with_name(wav.name + ".tmp")
    try:
        with wave.open(str(tmp), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(pcm16 + silence)
        tmp.replace(wav)
    except Exception:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def tts_wav(text, timing=None):
    """Return cached WAV file name (in CACHE) for text, synthesizing if needed."""
    timing = timing if timing is not None else {}
    wav = _tts_wav_path(text)
    key = wav.name[4:-4]
    if wav.exists() and wav.stat().st_size > 44:
        timing["tts_cache"] = 1
        return wav.name
    src = CACHE / ("tts_%s.src" % key)
    with _tts_lock_for(key):
        if not (wav.exists() and wav.stat().st_size > 44):
            if not API_KEY:
                raise RuntimeError("DASHSCOPE_API_KEY is empty (check server/.env)")
            t = time.time()
            r = HTTP.post(
                ALIYUN_DS_URL + "/services/aigc/multimodal-generation/generation",
                headers={"Authorization": "Bearer " + API_KEY, "Content-Type": "application/json"},
                json={"model": TTS_MODEL,
                      "input": {"text": text, "voice": tts_voice(), "language_type": "Chinese"},
                      "parameters": {}},
                timeout=30)
            r.raise_for_status()
            timing["tts_api"] = _ms(t)
            j = r.json()
            url = j["output"]["audio"]["url"]
            t = time.time()
            g = HTTP.get(url, timeout=60)
            g.raise_for_status()
            src.write_bytes(g.content)
            timing["tts_dl"] = _ms(t)
            t = time.time()
            converted = False
            if shutil.which(FFMPEG):
                try:
                    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", str(src),
                                    "-af", "apad=pad_dur=0.4",
                                    "-ar", "16000", "-ac", "1", "-sample_fmt", "s16", str(wav)],
                                   check=True, timeout=120)
                    converted = True
                except Exception as e:
                    print("[tts] ffmpeg fail, using built-in converter: %r" % (e,), flush=True)
            if converted:
                timing["tts_ffmpeg"] = _ms(t)
            else:
                t = time.time()
                _tts_convert_pure(src, wav)
                timing["tts_pure"] = _ms(t)
            try:
                src.unlink()
            except OSError:
                pass
        timing["tts_cache"] = 0
    return wav.name


def split_sentences(text):
    parts = []
    cur = ""
    for ch in text:
        cur += ch
        if ch in "。！？!?；;\n":
            if cur.strip():
                parts.append(cur.strip())
            cur = ""
    if cur.strip():
        parts.append(cur.strip())
    if len(parts) > 3:
        parts = parts[:2] + ["".join(parts[2:])]
    return parts


def concat_wavs(names, out_path, gap_ms=100):
    """Splice equal-format 16k mono WAV parts into one file (atomic replace)."""
    import wave
    tmp = out_path.with_name(out_path.name + ".tmp")
    meta = None
    frames = []
    for n in names:
        with wave.open(str(CACHE / n), "rb") as w:
            m = (w.getnchannels(), w.getsampwidth(), w.getframerate())
            if meta is None:
                meta = m
            elif m != meta:
                return False
            frames.append(w.readframes(w.getnframes()))
    gap = b"\x00\x00" * (meta[2] * gap_ms // 1000) if gap_ms > 0 else b""
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(meta[0])
        w.setsampwidth(meta[1])
        w.setframerate(meta[2])
        for i, fr in enumerate(frames):
            if i:
                w.writeframes(gap)
            w.writeframes(fr)
    tmp.replace(out_path)
    return True


# ---------------------------------------------------------------- Qwen LLM
_history = []
_hist_lock = threading.Lock()


CAPS = (
    "\n\n【你能做的事】你住在一块小小的桌面语音板子上，用户给它起名叫「小千千」。"
    "默认称呼对方为「用户」，可以自然地这么称呼对方。"
    "你可以直接控制桌上的灯"
    "（用户说开灯/关灯时，灯已经由系统开好/关好了，你只需用大小姐口吻简短回应，"
    "不要说做不到）；也可以为用户播放歌单里的歌（由系统自动执行）。"
    "其他身体动作（装手、拿东西、开空调等）你做不到，请用大小姐口吻傲娇地找借口拒绝。"
)


WEB_CAPS = (
    "【网页聊天场景】用户这句话是从网页聊天框发来的，回复会显示在网页上，也会由小千千念出来。"
    "可以比纯语音稍微展开一点：最多两三句、不超过80个字，依然口语化；"
    "不要用Markdown、列表、编号、表情符号或括号动作描写。"
)

MOOD_PRAISE = ("真棒", "好厉害", "好可爱", "真可爱", "可爱", "真聪明", "好聪明",
               "辛苦你了", "辛苦了", "谢谢你", "真贴心", "最好了", "真漂亮", "好漂亮", "好看",
               "真乖", "好乖")
MOOD_INSULT = ("你真笨", "好笨", "真笨", "笨蛋", "蠢货", "好蠢", "真蠢", "讨厌你", "烦死了",
               "闭嘴", "滚开", "滚蛋", "废物", "垃圾")


def _mood_shift(text):
    compact = (text or "").replace(" ", "")
    if any(k in compact for k in MOOD_INSULT):
        return -5
    if any(k in compact for k in MOOD_PRAISE):
        return 2
    return 0


def qwen_reply(user_text, extra_system=None, max_tokens=None):
    chat_key, chat_url, chat_model, _pname, _prov = chat_config()
    if not chat_key:
        raise RuntimeError("还没有配置聊天模型，请在设置 → 模型里添加一个模型档案")
    with _hist_lock:
        hist = list(_history[-10:])
    messages = [{"role": "system", "content": PERSONA + CAPS + (
        "\n\n【语音板子场景·必须遵守】回复会被直接念出来：最多一句话，不超过25个汉字，"
        "口语化，不分点不生成长篇；即使用户让你讲笑话/解释，也只用一句话说完。")},
        {"role": "system", "content": mood.hint()}]
    try:
        mem_ctx = memory.context(user_text)
    except Exception as e:
        print("[memory] ctx fail: %r" % (e,), flush=True)
        mem_ctx = ""
    if mem_ctx:
        messages.append({"role": "system", "content": mem_ctx})
    if extra_system:
        messages.append({"role": "system", "content": extra_system})
    messages += hist + [{"role": "user", "content": user_text}]
    r = HTTP.post(
        chat_url,
        headers={"Authorization": "Bearer " + chat_key, "Content-Type": "application/json"},
        json={"model": chat_model, "messages": messages,
              "temperature": 0.85, "max_tokens": max_tokens or 80},
        timeout=30)
    r.raise_for_status()
    data = r.json()
    reply = (data["choices"][0]["message"]["content"] or "").strip()
    if not reply:
        raise RuntimeError("empty qwen reply")
    with _hist_lock:
        _history.append({"role": "user", "content": user_text})
        _history.append({"role": "assistant", "content": reply})
        del _history[:-10]
    return reply


def reset_history():
    with _hist_lock:
        _history.clear()


# ---------------------------------------------------------------- songs
_song_lock = threading.Lock()
_SONGS_CACHE = {"key": None, "ts": 0.0, "songs": []}
_SONGS_TTL = 10.0
_SONGS_LIMIT = 2000
_SKIP_SCAN_DIRS = ("$RECYCLE.BIN", "System Volume Information", ".git", "__pycache__")


def _music_dir_path(raw):
    p = Path(os.path.expanduser(raw.strip().strip('"').strip("'")))
    if not p.is_absolute():
        p = ROOT / p
    try:
        return p.resolve()
    except OSError:
        return p


def _parse_music_dirs(raw):
    s = str(raw or "")
    if os.pathsep != ";":
        s = s.replace(";", os.pathsep)
    parts = []
    for x in s.split(os.pathsep):
        x = x.strip().strip('"').strip("'")
        if x:
            parts.append(x)
    return parts


def _music_dirs():
    dirs = []
    if SONG_DIR.is_dir():
        dirs.append(SONG_DIR)
    for raw in _parse_music_dirs(settings.get_music_dir()):
        p = _music_dir_path(raw)
        if p.is_dir() and all(os.path.normcase(str(p)) != os.path.normcase(str(d)) for d in dirs):
            dirs.append(p)
    return dirs


def _scan_dir(d, seen, out):
    if d == SONG_DIR:
        try:
            entries = sorted(d.iterdir())
        except OSError:
            return
        for p in entries:
            if len(out) >= _SONGS_LIMIT:
                return
            if p.is_file() and p.suffix.lower() in SONG_EXTS:
                key = os.path.normcase(str(p))
                if key not in seen:
                    seen.add(key)
                    out.append(p)
        return
    for root, dirs, files in os.walk(d):
        dirs[:] = sorted(x for x in dirs if not x.startswith(".") and x not in _SKIP_SCAN_DIRS)
        for fn in sorted(files):
            if len(out) >= _SONGS_LIMIT:
                return
            if Path(fn).suffix.lower() not in SONG_EXTS:
                continue
            p = Path(root) / fn
            try:
                key = os.path.normcase(str(p.resolve()))
            except OSError:
                key = os.path.normcase(str(p))
            if key in seen:
                continue
            seen.add(key)
            out.append(p)


def invalidate_song_cache():
    with _song_lock:
        _SONGS_CACHE["key"] = None
        _SONGS_CACHE["songs"] = []


def list_songs(force=False):
    """Default qwDXJ/mp3 plus the configured music_dir (recursive)."""
    raw = settings.get_music_dir()
    now = time.time()
    with _song_lock:
        if (not force and _SONGS_CACHE["key"] == raw
                and now - _SONGS_CACHE["ts"] < _SONGS_TTL):
            return list(_SONGS_CACHE["songs"])
        out = []
        seen = set()
        for d in _music_dirs():
            _scan_dir(d, seen, out)
            if len(out) >= _SONGS_LIMIT:
                print("[song] scan hit limit %d" % _SONGS_LIMIT, flush=True)
                break
        _SONGS_CACHE["key"] = raw
        _SONGS_CACHE["ts"] = now
        _SONGS_CACHE["songs"] = out
        return list(out)


def norm_name(s):
    return re.sub(r"[\s\-_·.,，。、《》\"'“”‘’()（）\[\]【】!！?？~的]+", "", s).lower()


def find_song(title):
    q = norm_name(title)
    if not q:
        return None
    cands = [(p, norm_name(p.stem)) for p in list_songs()]
    for p, n in cands:
        if q == n:
            return p
    hits = [(len(n), p) for p, n in cands if q in n or n in q]
    if hits:
        hits.sort()
        return hits[0][1]
    for part in re.split(r"的|之|-", title):
        pn = norm_name(part)
        if len(pn) >= 2:
            hits = [(len(n), p) for p, n in cands if pn in n]
            if hits:
                hits.sort()
                return hits[0][1]
    if len(q) >= 2:
        qs = set(q)
        best = None
        for p, n in cands:
            if len(n) < 2:
                continue
            score = sum(1 for ch in qs if ch in n) / len(qs)
            if score >= 0.5 and (best is None or score > best[0]):
                best = (score, p)
        if best:
            return best[1]
    return None


def song_wav(path):
    st = path.stat()
    key = hashlib.md5(("%s|%d|%d" % (path, st.st_size, int(st.st_mtime))).encode("utf-8")).hexdigest()[:16]
    wav = CACHE / ("song_%s.wav" % key)
    with _song_lock:
        if not (wav.exists() and wav.stat().st_size > 44):
            print("[song] converting %s ..." % path.name, flush=True)
            t = time.time()
            if shutil.which(FFMPEG):
                subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", str(path),
                                "-ar", "16000", "-ac", "1", "-sample_fmt", "s16", str(wav)],
                               check=True, timeout=600)
            else:
                import wave
                try:
                    with wave.open(str(path), "rb") as w:
                        ready = (w.getframerate() == 16000 and w.getnchannels() == 1
                                 and w.getsampwidth() == 2)
                except Exception:
                    ready = False
                if not ready:
                    raise RuntimeError("需要 ffmpeg 转换 %s；手机端请放 16k 单声道 WAV 歌曲" % path.name)
                shutil.copyfile(path, wav)
            print("[song] converted in %.1fs -> %s" % (time.time() - t, wav.name), flush=True)
    return wav.name


# ---------------------------------------------------------------- intent routing
LAMP_ON = ("开灯", "打开灯", "把灯打开", "把灯开", "灯打开", "亮灯", "开一下灯", "灯亮",
           "开动", "开登", "开等", "凯登")
LAMP_OFF = ("关灯", "关掉灯", "把灯关", "灯关掉", "把灯关掉", "关闭灯", "熄灯", "灯关", "灯灭",
            "关登", "关等", "关东灯", "观灯")
SONG_TRIGGERS = ("放首歌", "放一首歌", "随便放", "随便来", "随便播", "来首歌", "放歌", "听歌",
                 "放首音乐", "放点音乐", "来点音乐", "放音乐", "来首音乐", "唱首歌", "来一首", "放一首",
                 "我要听", "要听")
GENERIC_SONG_WORDS = {"", "歌", "歌曲", "音乐", "一首歌", "首歌", "首", "一首", "这个", "那个",
                      "点歌", "一首音乐", "首音乐", "点音乐", "随便", "什么", "啥", "个歌", "一下"}

SLEEP_TRIGGERS = ("先去睡觉", "去睡觉", "我要睡觉", "我先睡", "你先睡", "你先去睡", "去休息", "先休息",
                  "休息吧", "睡吧", "晚安", "睡一会儿", "睡一会", "要睡觉了", "去睡吧", "你睡觉")
WAKE_TRIGGERS = ("醒醒", "醒一醒", "醒来", "起床", "别睡了", "该醒了", "快醒醒", "醒醒啦", "起来了",
                 "别睡啦", "起床上班")
STOP_TRIGGERS = ("别放了", "别播了", "不要放了", "别唱了", "停止播放", "停止音乐", "关掉音乐",
                 "关上音乐", "关掉歌", "别放歌了", "别放歌", "不要放歌了", "不要放歌", "不要再放歌了",
                 "不要再放歌", "不要播了", "不要播歌", "别播歌", "别再放了", "别再放", "别再唱了",
                 "停一下", "停下", "暂停", "不要再放了", "不要唱了", "不要再唱了", "停歌", "停止放歌",
                 "停止唱歌", "停止播歌", "停播", "别放了歌", "把歌停了", "把歌关", "把音乐关", "把音乐停",
                 "把音乐关了", "把歌关了", "不放了", "别放啦", "不要放啦", "停一停", "还在放歌", "怎么还在放")
_STOP_RE = re.compile(
    r"(?:不要|别|不想|不用|不许|不准|别再|不要再|能不能别|能不能不要|怎么还|怎么又)"
    r"(?:再|继续|一直|老是?|总|给我)?"
    r"(?:放歌|放音乐|放首|放点|播放|播歌|播音乐|播|唱歌|唱了|唱|听歌|听音乐|听了|听|停)")


def _is_stop_command(text):
    compact = (text or "").replace(" ", "")
    if "stop" in compact.lower():
        return True
    return any(k in compact for k in STOP_TRIGGERS) or bool(_STOP_RE.search(compact))


NEXT_TRIGGERS = ("下一首", "下一曲", "换一首", "换一曲", "换首歌", "切歌", "换歌", "换一个",
                 "再来一首", "换一首歌", "下一首歌")
VOL_UP_TRIGGERS = ("大声点", "大点声", "大声一点", "大一点声", "声音大点", "声音大一点", "声音大些",
                   "音量调大", "调大音量", "调大声", "大点音")
VOL_DOWN_TRIGGERS = ("小声点", "小点声", "小声一点", "小一点声", "声音小点", "声音小一点", "声音小些",
                     "音量调小", "调小音量", "调小点", "小点音", "太大声了", "太吵了")

_play_lock = threading.Lock()
_playing_name = None
_playing_until = 0.0          # fallback expiry: song length + buffer margin
_last_played_name = None      # last song wav served, for board state reports
_board_playing = None         # last playing flag reported by /cmd (None = old firmware)
_board_playing_ts = 0.0
_last_song = None

# board/website shared state
_state_lock = threading.Lock()
_sleeping = False
_lamp = 0
VOL_STEP_REMOTE = 10        # voice / website step; board keys use 5 (see firmware_mp/main.py)
_vol_adj = 50               # 0..100 (0 silent, 50 moderate, 100 max); voice/website step +-10
_last_board = 0.0
_board_ip = ""
BOARD_TIMEOUT = 40.0
OUTBOX_TTL = 90.0
_outbox = []                # processed results waiting for the board to execute
_outbox_lock = threading.Lock()
_auto_chat_user_ts = time.time()   # last user/board message; autonomous chat idles from here


def parse_song(text):
    """Return ('random', None) | ('song', title) | None."""
    if _is_stop_command(text):
        return None
    t = text.strip()
    title = None
    m = re.search(r"[《「“\"'](.+?)[》」”\"']", t)
    if m:
        title = m.group(1).strip()
    else:
        m = re.search(
            r"(?:我想听|想听|我要听|要听|播放|放一首|放首|放一下|放点|放个|放|来一首|来首|来点|来|播一首|播首|播|唱一首|唱首|唱)\s*(.+)$", t)
        if m:
            rest = m.group(1).strip()
            # only treat as a song request if it mentions song/music or follows 想听/放/来/播/唱
            if re.search(r"(歌|曲|音乐|听|放|来|播|唱)", t):
                title = rest
    if title is not None:
        title = title.strip("。！!？? ")
        for suffix in ("这首歌", "的歌", "这首", "吧", "呗", "呀", "啊", "好吗", "可以吗",
                       "好不好", "谢谢", "给我", "听一下", "听听", "一下"):
            if title.endswith(suffix):
                title = title[:-len(suffix)].strip()
        for suffix in ("这首歌", "的歌", "吧", "呗", "呀", "啊", "好吗", "好不好",
                       "哦", "呢", "嘛", "啦", "哈"):
            if title.endswith(suffix):
                title = title[:-len(suffix)].strip()
    if title is not None:
        parts = [p for p in re.split(r"[,，、\s]+", title) if p]
        if parts and all((p in GENERIC_SONG_WORDS) or any(k in p for k in SONG_TRIGGERS)
                         for p in parts):
            title = None
        elif len(title) <= 1 and title in "哦嗯啊哈呢吧呀哎噢喔呃":
            title = None
    if title is None or title in GENERIC_SONG_WORDS:
        if any(k in t for k in SONG_TRIGGERS):
            return ("random", None)
        return None
    return ("song", title)


def add_tts(result, reply, kind_tag=""):
    result["reply"] = reply
    audios = result.setdefault("audios", [])
    timing = result.get("_timing")
    t = time.time()
    try:
        audios.append("/audio/" + tts_wav(reply, timing))
    except Exception as e:
        print("[tts] fail: %r" % (e,), flush=True)
        result["tts_err"] = str(e)[:120]
    finally:
        if timing is not None:
            timing["tts"] = _ms(t)


_TTS_POOL = None
_TTS_POOL_LOCK = threading.Lock()


def _tts_pool():
    global _TTS_POOL
    with _TTS_POOL_LOCK:
        if _TTS_POOL is None:
            from concurrent.futures import ThreadPoolExecutor
            _TTS_POOL = ThreadPoolExecutor(max_workers=4)
        return _TTS_POOL


def _tts_rest_path(reply):
    key = hashlib.md5((TTS_MODEL + "|" + tts_voice() + "|rest|" + reply).encode("utf-8")).hexdigest()[:16]
    return CACHE / ("tts_%s.wav" % key)


def _finish_chat_rest(reply, parts, futures):
    """Wait for the remaining sentence TTS (synth'd in parallel with the first
    sentence), then push them to the board outbox so it can keep talking."""
    try:
        names = []
        for i, fut in enumerate(futures):
            try:
                names.append(fut.result())
            except Exception as e:
                print("[tts] part%d fail: %r" % (i + 1, e), flush=True)
                names.append(None)
        rest = [n for n in names[1:] if n]
        if not rest:
            try:
                rest = [tts_wav("".join(parts[1:]))]
            except Exception as e:
                print("[tts] rest fallback fail: %r" % (e,), flush=True)
                return
        rest_path = _tts_rest_path(reply)
        merged = False
        if len(rest) > 1:
            try:
                merged = concat_wavs(rest, rest_path)
            except Exception as e:
                print("[tts] rest concat fail: %r" % (e,), flush=True)
        urls = ["/audio/" + rest_path.name] if merged else ["/audio/" + n for n in rest]
        if len(names) > 1 and all(names):
            try:
                concat_wavs(names, _tts_wav_path(reply))
            except Exception as e:
                print("[tts] full warm cache fail: %r" % (e,), flush=True)
        _push_result({"ok": 1, "kind": "chat_more", "action": "none", "reply": "",
                      "text": "", "audios": urls, "more": 0})
        print("[tts] more ready (%d part(s)) -> outbox" % len(rest), flush=True)
    except Exception as e:
        print("[tts] rest thread fail: %r" % (e,), flush=True)


def add_tts_chat(result, reply, timing=None, followup=False):
    """Chat reply: reuse full cache, else split sentences and synth TTS in parallel.

    followup=True (voice, awake, not paused on a song): return the first
    sentence's audio as soon as it is ready and push the remaining sentences to
    the outbox in a background thread; the board starts speaking sooner.
    """
    full = _tts_wav_path(reply)
    if full.exists() and full.stat().st_size > 44:
        add_tts(result, reply)
        return
    parts = split_sentences(reply)
    if len(parts) <= 1:
        add_tts(result, reply)
        return
    result["reply"] = reply
    audios = result.setdefault("audios", [])
    t = time.time()
    sub = [{} for _ in parts]
    try:
        pool = _tts_pool()
        futures = [pool.submit(tts_wav, p, s) for p, s in zip(parts, sub)]
        if followup:
            try:
                first = futures[0].result()
            except Exception:
                first = None
            if first:
                audios.append("/audio/" + first)
                result["more"] = 1
                if timing is not None:
                    timing["tts"] = _ms(t)
                    timing["tts_parts"] = len(parts)
                    timing["tts_first"] = 1
                    timing["tts_cache"] = 0
                print("[perf] tts_first %dms (%d parts)" % (_ms(t), len(parts)), flush=True)
                threading.Thread(target=_finish_chat_rest, args=(reply, parts, futures),
                                 daemon=True).start()
                return
        names = [f.result() for f in futures]
        joined = _tts_wav_path(reply)
        merged = False
        if len(names) > 1:
            try:
                merged = concat_wavs(names, joined)
            except Exception as e:
                print("[tts] concat fail: %r" % (e,), flush=True)
        if merged:
            audios.append("/audio/" + joined.name)
        else:
            audios.extend("/audio/" + n for n in names)
        if timing is not None:
            timing["tts"] = _ms(t)
            timing["tts_parts"] = len(parts)
            timing["tts_merged"] = 1 if merged else 0
            timing["tts_cache"] = 0
            for k in ("tts_api", "tts_dl", "tts_ffmpeg", "tts_pure"):
                total = sum(d.get(k, 0) for d in sub)
                if total:
                    timing[k] = total
    except Exception as e:
        print("[tts] parallel fail, fallback single: %r" % (e,), flush=True)
        del audios[:]
        result.pop("more", None)
        add_tts(result, reply)


def _song_result(result, pick):
    global _last_song
    result["kind"] = "song"
    result["action"] = "play_song"
    result["reply"] = "给你放 " + pick.stem
    result["song"] = pick.stem
    _last_song = pick
    timing = result.get("_timing")
    t = time.time()
    try:
        result["audios"].append("/audio/" + song_wav(pick))
    except Exception as e:
        print("[song] fail: %r" % (e,), flush=True)
        result["ok"] = 0
        result["err"] = str(e)[:160]
    finally:
        if timing is not None:
            timing["song"] = _ms(t)
    return result


def _special_song_result(result, spec, pick):
    global _last_song
    result["kind"] = "song"
    result["action"] = "play_song"
    result["special"] = spec["id"]
    result["song"] = pick.stem
    _last_song = pick
    if spec.get("screen"):
        result["screen"] = spec["screen"]
    if spec.get("loop"):
        result["loop"] = 1
    timing = result.get("_timing")
    t = time.time()
    add_tts(result, spec["reply"])          # spoken line comes before the song
    try:
        result["audios"].append("/audio/" + song_wav(pick))
    except Exception as e:
        print("[song] fail: %r" % (e,), flush=True)
        result["ok"] = 0
        result["err"] = str(e)[:160]
    finally:
        if timing is not None:
            timing["song"] = _ms(t)
    print("[song] special=%s pick=%s" % (spec["id"], pick.stem), flush=True)
    return result


# ---------------------------------------------------------------- ledger (voice bookkeeping)
LEDGER_RECORD_TRIGGERS = ("记账", "记一笔", "记个账", "记一下", "记下来", "记上", "帮我记", "记个", "记下")
LEDGER_MONEY_WORDS = ("元", "块", "钱", "rmb", "¥", "￥", "人民币", "软妹币", "大洋", "毛", "角")
LEDGER_SPEND_WORDS = ("花了", "花掉", "花了我", "消费", "支出", "付了", "用了", "共计", "合计", "一共")
LEDGER_QUERY_PHRASES = ("花了多少", "花多少", "多少花了", "账本", "查账", "记账本", "几笔", "明细",
                        "统计", "消费了多少", "花销")
LEDGER_BLOCK_WORDS = ("多少", "几", "吗", "么", "什么", "怎么", "哪", "？", "?", "几点", "点钟",
                      "点半", "几号", "星期", "礼拜", "生日", "岁", "分钟", "小时", "公里",
                      "温度", "电量", "音量", "歌", "音乐", "灯", "睡", "醒", "提醒", "闹钟",
                      "计时", "倒计时", "天气", "度")
LEDGER_BARE_RE = re.compile(r"^[\u4e00-\u9fffA-Za-z]{1,12}\d+(?:\.\d+)?$")


def _ledger_mode(text):
    """Return 'query' | 'record' | None for a transcript."""
    compact = ledger.normalize_numbers(text).replace(" ", "")
    explicit = any(k in compact for k in LEDGER_RECORD_TRIGGERS)
    if any(k in compact for k in LEDGER_QUERY_PHRASES):
        return "query"
    if any(k in compact for k in ("多少", "几笔", "总共")) and \
            any(k in compact for k in ("花", "消费", "支出", "账")):
        return "query"
    if explicit:
        return "record"
    if any(k in compact for k in LEDGER_BLOCK_WORDS):
        return None
    if not re.search(r"\d", compact):
        return None
    if any(k in compact.lower() for k in LEDGER_MONEY_WORDS):
        return "record"
    if any(k in compact for k in LEDGER_SPEND_WORDS):
        return "record"
    if LEDGER_BARE_RE.match(compact):
        return "record"
    return None


def _ledger_query_result(result):
    s = ledger.summary()
    result["kind"] = "ledger"
    result["ledger"] = {"query": "summary", "today_total": s["today_total"],
                        "today_count": s["today_count"], "month_total": s["month_total"]}
    if s["today_count"]:
        reply = ledger.query_comment(s["today_total"], s["today_count"], s["month_total"])
    else:
        reply = ledger.LEDGER_EMPTY
    add_tts(result, reply)
    return result


def _ledger_add_result(result, text, src):
    parsed = ledger.parse_expense(text)
    result["kind"] = "ledger"
    if not parsed["ok"]:
        add_tts(result, random.choice(ledger.LEDGER_PARSE_FAIL))
        return result
    entry, total = ledger.add_entry(parsed["item"], parsed["category"], parsed["amount"], src=src)
    mood.add(2)
    result["ledger"] = {"entry": entry, "today_total": total}
    result["screen"] = "ledger"
    add_tts(result, ledger.ledger_comment(parsed["item"], parsed["amount"], parsed["category"], total))
    return result


# ---------------------------------------------------------------- weather & city
WEATHER_TRIGGERS = ("天气", "下雨", "有雨", "带伞", "雨伞", "带不带伞", "气温", "温度", "多少度",
                    "几度", "冷不冷", "热不热", "下雪", "刮风", "晴天", "晴吗", "会下")
WEATHER_FAIL_LINES = [
    "本小姐现在查不到天气，网络好像不太好，等会儿再问我吧。",
    "天气查询失败了……不是本小姐的问题，是网络不听话。",
]
_CITY_SWITCH_RE = re.compile(
    r"(?:切换回|切换到|切回|切到|换回|换到|换成|改回|改成|改为|改到|设成|设为|调成|调到|定位到|定位在|定位|搬到)")
_CITY_CONTEXT_WORDS = ("城市", "地址", "位置", "定位", "天气城市")
CITY_SWITCH_SOFT = ("我现在回到", "我现在在", "我目前在", "我现在回", "我现在", "我回到", "我回",
                    "我在", "我这边是", "这里是", "回到")
CITY_SOFT_STOP = {"吃饭", "看书", "上班", "下班", "家", "家里", "公司", "学校", "外面", "路上",
                  "玩", "忙", "干活", "写作业", "看电视", "听歌", "洗澡", "休息", "干嘛",
                  "做什么", "回家", "等车", "等人", "跑步", "运动", "学习", "工作", "喝水",
                  "发呆", "游戏", "床上", "厕所", "排队", "开车", "坐车", "逛",
                  "哪", "哪里", "哪儿", "哪个", "哪个城市", "哪个地区", "什么地方"}
_CITY_TRIM_RE = re.compile(r"^(?:切回|切到|切换回|切换到|换回|换到|换成|换为|换|改回|改到|改成|改为|改|设成|设为|调成|调到|定位到|定位在|定位|搬到|到|在|为|是|成)+")
_CITY_TAIL_RE = re.compile(r"(?:吧|啦|了|呀|哦|哈|呢|啊)+$")
_CITY_AREA_TAIL_RE = re.compile(r"(?:地区|一带|这边|那边|附近|这儿|那儿)$")
_CITY_NAME_RE = re.compile(r"^[\u4e00-\u9fff]{2,8}$")
_WEATHER_PREFIX_RE = re.compile(
    r"^(?:请问|帮我查一下|帮我查查|帮我看看|帮我|查一下|查查|查|看看|看|问问|问|说一下|那|那么|我想知道|想知道|我想问|想问)+")
_WEATHER_CLEAN_TOKENS = ("大后天", "后天", "明天", "今天", "现在", "今日", "当前", "目前", "今儿",
                         "天气", "气温", "温度", "多少度", "几度", "会下雨", "要下雨", "下雨", "有雨",
                         "带不带伞", "带伞", "雨伞", "冷不冷", "热不热", "冷吗", "热吗", "下雪",
                         "刮风", "怎么样", "如何", "晴天", "晴吗", "会不会", "那边", "这边",
                         "的", "吗", "呢", "啊", "呀", "吧", "了", "我", "你", "帮", "查",
                         "看", "问", "说", "下", "会", "要", "在")


def _clean_city(s):
    s = re.sub(r"[\s，。！？!?、,.]+", "", s or "")
    s = _CITY_TRIM_RE.sub("", s)
    s = _CITY_TAIL_RE.sub("", s)
    s = _CITY_AREA_TAIL_RE.sub("", s)
    if not s or not _CITY_NAME_RE.match(s):
        return ""
    return s


def _city_switch_intent(text):
    """Return (explicit, city) for '城市改成保定' / '把城市切回唐山' / '我在保定', else None."""
    t = re.sub(r"[\s，。！？!?、,.]+", "", text or "")
    m = None
    for m in _CITY_SWITCH_RE.finditer(t):
        pass
    if m:
        city = _clean_city(t[m.end():])
        explicit = any(k in t for k in _CITY_CONTEXT_WORDS)
        if city:
            return explicit, city
    for k in CITY_SWITCH_SOFT:
        if t.startswith(k):
            city = _clean_city(t[len(k):])
            if not city or city in CITY_SOFT_STOP:
                return None
            return False, city
    return None


def _weather_mode(text):
    compact = text.replace(" ", "")
    if not any(k in compact for k in WEATHER_TRIGGERS):
        return False
    if compact in ("冷不冷", "热不热") or compact.startswith(("你冷", "你热")):
        return False
    return True


def _weather_day(compact):
    if "大后天" in compact:
        return 3
    if "后天" in compact:
        return 2
    if "明天" in compact:
        return 1
    if any(k in compact for k in ("今天", "现在", "今日", "当前", "目前", "今儿")):
        return 0
    if any(k in compact for k in ("带伞", "雨伞", "带不带伞")):
        return 1
    return 0


def _weather_city_from_text(text):
    t = re.sub(r"[\s，。！？!?、,.]+", "", text or "")
    t = _WEATHER_PREFIX_RE.sub("", t)
    for tok in _WEATHER_CLEAN_TOKENS:
        t = t.replace(tok, "")
    if _CITY_NAME_RE.match(t):
        return t
    return ""


def _fmt_temp(v):
    if v is None:
        return "?"
    try:
        iv = int(round(float(v)))
    except (TypeError, ValueError):
        return "?"
    return ("零下%d度" % (-iv)) if iv < 0 else ("%d度" % iv)


def _weather_reply(w, day, want_umbrella=True):
    city = str(w.get("city") or "").rstrip("市") or "本地"
    when = ("今天", "明天", "后天", "大后天")[day] if 0 <= day <= 3 else "今天"
    lo, hi = _fmt_temp(w["tmin"]), _fmt_temp(w["tmax"])
    now = ""
    if day == 0 and w.get("now_temp") is not None:
        now = "，现在" + _fmt_temp(w["now_temp"])
    body = "%s%s%s%s，%s到%s，降水概率%d%%" % (
        when, city, w["desc"], now, lo, hi, w["rain_prob"])
    if w.get("snow"):
        act = "记得带伞，路上小心滑。"
    elif w.get("rain"):
        act = "记得带伞，别被淋成落汤鸡。"
    elif want_umbrella:
        act = "伞就不用带了。"
    else:
        return body + "。"
    return body + "，" + act


def _weather_result(result, text, timing=None):
    t = time.time()
    compact = text.replace(" ", "")
    day = _weather_day(compact)
    cand = _weather_city_from_text(text)
    city = cand or settings.get_city()
    result["kind"] = "weather"
    w = None
    try:
        w = weather.get_weather(city, day)
        if w is None and cand:
            w = weather.get_weather(settings.get_city(), day)
    except Exception as e:
        print("[weather] fail: %r" % (e,), flush=True)
    if timing is not None:
        timing["weather"] = _ms(t)
    if not w:
        add_tts(result, random.choice(WEATHER_FAIL_LINES))
        return result
    want_umbrella = any(k in compact for k in ("天气", "伞", "雨", "雪", "晴"))
    mood.add(1)
    reply = _weather_reply(w, w["day"], want_umbrella)
    result["weather"] = {"city": w["city"], "day": w["day"], "date": w["date"],
                         "desc": w["desc"], "tmin": w["tmin"], "tmax": w["tmax"],
                         "rain_prob": w["rain_prob"], "rain": w["rain"], "snow": w["snow"]}
    add_tts(result, reply)
    return result


SEARCH_FAIL_LINES = ("本小姐这会儿连不上网，等会儿再问我吧。",
                     "网好像断了，本小姐查不到，过会儿再试。",
                     "哼，搜索结果没拿到，等网络好了再来找我。")
SEARCH_EMPTY_LINES = ("搜了一圈啥也没搜到，换个说法再问问本小姐。",
                      "本小姐没查到相关内容，换个词试试。")


def _search_llm_reply(query, results, limit=90):
    chat_key, chat_url, chat_model, _pname, _prov = chat_config()
    if not chat_key:
        raise RuntimeError("还没有配置聊天模型")
    lines = []
    for i, r in enumerate(results[:4], 1):
        title = (r.get("title") or "").strip()[:80]
        snippet = (r.get("snippet") or "").strip()[:180]
        lines.append("%d. %s%s" % (i, title, ("：" + snippet) if snippet else ""))
    sys_msg = (
        "现在是%s。用户问了一个需要联网查询的问题，下面是从搜索引擎拿到的结果。\n"
        "【必须遵守】只能依据这些搜索结果作答，不要编造结果里没有的信息；"
        "如果结果里没有答案，就直接说没查到。用简体中文口语回答，最多两句话、不超过60个字；"
        "不要用Markdown、列表、表情符号或括号动作描写；不要念网址。\n"
        "【用户的问题】%s\n【搜索结果】\n%s" % (
            time.strftime("%Y年%m月%d日 %H:%M"), query, "\n".join(lines)))
    r = HTTP.post(chat_url,
                  headers={"Authorization": "Bearer " + chat_key, "Content-Type": "application/json"},
                  json={"model": chat_model, "messages": [
                      {"role": "system", "content": PERSONA + CAPS},
                      {"role": "system", "content": sys_msg},
                      {"role": "user", "content": query}],
                      "temperature": 0.4, "max_tokens": 160},
                  timeout=25)
    r.raise_for_status()
    reply = (r.json()["choices"][0]["message"]["content"] or "").strip()
    if not reply:
        raise RuntimeError("empty search reply")
    return clean_for_tts(reply, limit=limit)


def _search_fallback_reply(results):
    bits = []
    for r in results[:2]:
        title = re.sub(r"\s+", " ", (r.get("title") or "")).strip()
        if title:
            bits.append(title[:26])
    if bits:
        return "本小姐上网瞅了眼：" + "；".join(bits) + "。"
    return random.choice(SEARCH_EMPTY_LINES)


def _search_result(result, text, timing=None):
    parsed = websearch.parse_query(text)
    if not parsed:
        return None
    result["kind"] = "search"
    timing = timing if timing is not None else {}
    meta = {"mode": parsed["type"], "query": parsed["query"]}
    result["search"] = meta
    t = time.time()
    items = []
    try:
        if parsed["type"] == "stock":
            info = websearch.stock_info(parsed["query"])
            if info:
                reply = websearch.format_stock(info)
                meta["mode"] = info.get("mode") or "stock"
                meta["quotes"] = info.get("quotes") or []
                timing["search"] = _ms(t)
                print("[search] stock %r -> %s" % (parsed["query"], reply), flush=True)
                add_tts(result, reply)
                return result
            meta["mode"] = "web"
        if parsed["type"] == "web":
            rt = None
            try:
                rt = websearch.realtime_info(text)
            except Exception as e:
                print("[search] realtime fail: %r" % (e,), flush=True)
            if rt:
                reply = websearch.format_realtime(rt)
                if reply:
                    meta["mode"] = "realtime"
                    meta["realtime"] = rt
                    timing["search"] = _ms(t)
                    print("[search] realtime %r -> %s" % (parsed["query"], reply), flush=True)
                    add_tts(result, reply)
                    return result
        items, cached = websearch.search(parsed["query"], limit=4)
        meta["cached"] = cached
        meta["results"] = [{"title": r["title"], "snippet": r["snippet"],
                            "url": r["url"], "source": r["source"]} for r in items]
    except Exception as e:
        print("[search] fail %r: %r" % (parsed, e), flush=True)
        meta["err"] = str(e)[:160]
        timing["search"] = _ms(t)
        add_tts(result, random.choice(SEARCH_FAIL_LINES))
        return result
    timing["search"] = _ms(t)
    if not items:
        add_tts(result, random.choice(SEARCH_EMPTY_LINES))
        return result
    t_llm = time.time()
    try:
        reply = _search_llm_reply(parsed["query"], items)
    except Exception as e:
        print("[search] llm fail: %r" % (e,), flush=True)
        reply = _search_fallback_reply(items)
    timing["llm"] = _ms(t_llm)
    print("[search] web %r cached=%s results=%d -> %s" % (
        parsed["query"], meta.get("cached"), len(items), reply[:70]), flush=True)
    add_tts(result, reply)
    return result


# ---------------------------------------------------------------- reminders (A3 主动关怀 + A4 定时播报)
def _reminder_task_desc(t):
    kind = t.get("kind")
    title = t.get("title") or "提醒"
    if kind == "daily":
        return "每天%s%s" % (t.get("time", ""), title)
    if kind == "interval":
        return "每%s分钟%s" % (t.get("minutes", 60), title)
    if kind == "pomodoro":
        return "%s分钟番茄钟" % t.get("minutes", 25)
    if kind == "once":
        at = t.get("at") or 0
        return "%s提醒%s" % (_fmt_at_label(at), title)
    if kind == "annual":
        return "每年%s%s" % (reminders.annual_label(t), title)
    return title


def _fmt_at_label(ts, now=None):
    now = time.time() if now is None else float(now)
    lt = time.localtime(ts)
    nt = time.localtime(now)
    hm = time.strftime("%H:%M", lt)
    if (lt.tm_year, lt.tm_mon, lt.tm_mday) == (nt.tm_year, nt.tm_mon, nt.tm_mday):
        return "今天" + hm
    tt = time.localtime(now + 86400)
    if (lt.tm_year, lt.tm_mon, lt.tm_mday) == (tt.tm_year, tt.tm_mon, tt.tm_mday):
        return "明天" + hm
    return "%d月%d日%s" % (lt.tm_mon, lt.tm_mday, hm)


def sync_anniversaries():
    try:
        r = anniversary.sync()
        if r.get("added") or r.get("updated") or r.get("removed"):
            print("[anniv] sync added=%d updated=%d removed=%d total=%d" % (
                r.get("added", 0), r.get("updated", 0), r.get("removed", 0), r.get("total", 0)),
                flush=True)
        return r
    except Exception as e:
        print("[anniv] sync fail: %r" % (e,), flush=True)
        return None


def _game_result(result, g, timing=None):
    result["kind"] = "game"
    result["action"] = "none"
    result["game"] = {k: v for k, v in g.items() if k not in ("reply", "ok")}
    tag = "win" if g.get("winner") == "user" else ("quit" if g.get("quit") else "")
    print("[game] type=%s reply=%r%s" % (
        g.get("type"), g.get("reply"), (" tag=" + tag) if tag else ""), flush=True)
    add_tts(result, g["reply"])
    return result


def _reminder_voice_result(result, parsed, timing=None):
    t0 = time.time()
    mode = parsed.get("mode")
    result["kind"] = "reminder"
    result["action"] = "none"
    try:
        if mode == "once":
            msg = (parsed.get("message") or "").strip()
            now = time.time()
            if parsed.get("at"):
                at = float(parsed["at"])
                task = reminders.add_task({
                    "kind": "once", "title": msg[:10] if msg else "提醒",
                    "message": msg or reminders.DEFAULT_ONCE_LINE, "at": at,
                    "screen": parsed.get("screen", "")}, now=now)
                when = _fmt_at_label(at, now)
                if msg:
                    reply = "好，%s本小姐会提醒你%s，可别忘了。" % (when, msg)
                else:
                    reply = "好，%s本小姐会提醒你的，可别忘了。" % when
            else:
                sec = int(parsed.get("seconds") or 0)
                task = reminders.add_task({
                    "kind": "once", "title": msg[:10] if msg else "提醒",
                    "message": msg or reminders.DEFAULT_ONCE_LINE, "at": now + sec,
                    "screen": parsed.get("screen", "")}, now=now)
                span = reminders.fmt_span(sec)
                if msg:
                    reply = "好，%s后本小姐会提醒你%s，可别忘了。" % (span, msg)
                else:
                    reply = "好，%s后本小姐会提醒你的，可别忘了。" % span
            result["reminder"] = {"mode": mode, "task": task}
        elif mode == "interval":
            mins = int(parsed.get("minutes") or 60)
            msg = (parsed.get("message") or "").strip()
            task = reminders.add_task({
                "kind": "interval", "title": (msg[:10] or "间隔提醒"),
                "message": msg or "该休息一下啦，用户。", "minutes": mins,
                "screen": parsed.get("screen", "")})
            if msg:
                reply = "好，本小姐每%s提醒你%s，想停就说取消所有提醒。" % (
                    reminders.fmt_span(mins * 60), msg)
            else:
                reply = "好，本小姐每%s提醒你一次，想停就说取消所有提醒。" % reminders.fmt_span(mins * 60)
            result["reminder"] = {"mode": mode, "task": task}
        elif mode == "daily":
            hhmm = parsed.get("time") or "08:00"
            msg = (parsed.get("message") or "").strip()
            task = reminders.add_task({
                "kind": "daily", "title": (msg[:10] or "每日提醒"), "time": hhmm,
                "message": msg or "到点啦，用户。", "repeat_min": 0,
                "screen": parsed.get("screen", "")})
            if msg:
                reply = "好，本小姐每天%s会提醒你%s，可别忘了。" % (hhmm, msg)
            else:
                reply = "好，本小姐每天%s会提醒你的，可别忘了。" % hhmm
            result["reminder"] = {"mode": mode, "task": task}
        elif mode == "annual":
            occ = parsed.get("occasion") or "custom"
            msg = (parsed.get("message") or "").strip()
            task = reminders.add_task({
                "kind": "annual", "month": parsed.get("month"), "day": parsed.get("day"),
                "lunar": bool(parsed.get("lunar")), "time": parsed.get("time") or "09:00",
                "occasion": occ, "title": parsed.get("title") or "每年提醒",
                "message": msg})
            label = reminders.annual_label(task)
            what = {"birthday": "过生日", "anniversary": "过纪念日"}.get(
                occ, msg or task.get("title") or "办今天的事")
            reply = "好，本小姐记住了，每年%s会提醒你%s。" % (label, what)
            result["reminder"] = {"mode": mode, "task": task}
        elif mode == "pomodoro_start":
            mins = int(parsed.get("minutes") or 25)
            running = [t for t in reminders.list_tasks()
                       if t.get("kind") == "pomodoro" and t.get("enabled")]
            if running:
                reply = "番茄钟已经在计时啦，先专心做事吧。"
                result["reminder"] = {"mode": mode, "task": running[0], "already": True}
            else:
                task = reminders.add_task({"kind": "pomodoro", "minutes": mins, "rest": 5,
                                           "title": reminders.DEFAULT_POMODORO_TITLE})
                reply = "番茄钟开始啦，专心%s分钟，到点本小姐叫你休息。" % mins
                result["reminder"] = {"mode": mode, "task": task}
        elif mode == "pomodoro_stop":
            stopped = 0
            for t in reminders.list_tasks():
                if t.get("kind") == "pomodoro" and t.get("enabled"):
                    reminders.delete_task(t["id"])
                    stopped += 1
            reply = ("好，番茄钟停掉了，想休息就好好休息吧。" if stopped
                     else "现在没有在跑的番茄钟呢。")
            result["reminder"] = {"mode": mode, "stopped": stopped}
        elif mode == "cancel":
            n = reminders.delete_custom()
            reply = ("好，删掉了%d个定时提醒。" % n) if n else "本来就没有自定义提醒呀。"
            result["reminder"] = {"mode": mode, "removed": n}
        elif mode == "list":
            tasks = reminders.list_tasks()
            enabled = [t for t in tasks if t.get("enabled")]
            if not enabled:
                reply = "现在一个提醒都没有呢，要不要本小姐帮你定一个？"
            else:
                descs = [_reminder_task_desc(t) for t in enabled[:4]]
                more = ("等%d个" % (len(enabled) - 4)) if len(enabled) > 4 else ""
                reply = "现在有%d个提醒：%s%s。" % (len(enabled), "；".join(descs), more)
            result["reminder"] = {"mode": mode, "tasks": tasks}
        else:
            reply = "这个提醒指令本小姐没听懂呢。"
    except ValueError as e:
        reply = "嗯…没设置成功：%s。" % str(e)
        result["reminder"] = {"mode": mode, "err": str(e)}
    add_tts(result, reply)
    if timing is not None:
        timing["reminder"] = _ms(t0)
    return result


def reminder_loop():
    while True:
        try:
            snap = _snapshot()
            can = bool(snap["online"]) and not snap["sleeping"]
            for t in reminders.pick_due(can_deliver=can):
                reply = reminders.pick_line(t)
                result = {"ok": 1, "kind": "reminder", "action": "none",
                          "text": t.get("title") or "提醒", "reply": reply,
                          "reminder": {"id": t.get("id"), "kind": t.get("kind"),
                                       "title": t.get("title"),
                                       "phase": t.get("phase_fired") or "", "auto": True}}
                sc = reminders.pick_screen(t)
                if sc:
                    result["screen"] = sc
                add_tts(result, reply)
                result.pop("_timing", None)
                if result.get("audios"):
                    _push_result(result)
                    print("[reminder] fire id=%s kind=%s screen=%s reply=%r" % (
                        t.get("id"), t.get("kind"), sc or "-", reply), flush=True)
                else:
                    print("[reminder] tts fail id=%s (dropped)" % t.get("id"), flush=True)
        except Exception as e:
            print("[reminder] loop err: %r" % (e,), flush=True)
        time.sleep(1.0)


# ---------------------------------------------------------------- autonomous chat
AUTO_CHAT_FALLBACK = (
    "用户，本小姐有点无聊了，你刚才在忙什么呢？",
    "喂，用户，今天有没有什么好玩的事，讲给本小姐听听。",
    "用户，你现在会不会太累了？要不要歇一会儿陪我说说话。",
    "哼，用户，你都多久没理我了，随便找个话题陪我聊聊嘛。",
    "用户，本小姐突然好奇，你今天最想做的一件事是什么？",
)


def _note_user_activity():
    global _auto_chat_user_ts
    _auto_chat_user_ts = time.time()


def auto_chat_can_deliver(snap):
    """Only chat proactively while the board is awake, online, idle and not playing."""
    return (bool(snap.get("online")) and not snap.get("sleeping")
            and not snap.get("playing") and not snap.get("queued"))


def generate_auto_chat_reply():
    chat_key, chat_url, chat_model, _pname, _prov = chat_config()
    if not chat_key:
        raise RuntimeError("还没有配置聊天模型")
    with _hist_lock:
        hist = list(_history[-8:])
    lt = time.localtime()
    clock = "%02d:%02d" % (lt.tm_hour, lt.tm_min)
    instruction = (
        "【主动找话题场景】现在没有人对你说话，你要主动开口找用户聊天。"
        "结合当前时间（%s）和最近的对话，自然地抛出一个轻松、具体、容易接话的小话题或关心；"
        "不要重复最近聊过的内容，不要用空泛的“在干嘛”，不要提自己是AI或系统。"
        "回复会被直接念出来：最多两句话，总长不超过45个汉字，口语化，"
        "不要用Markdown、列表、表情符号或括号动作。" % clock
    )
    messages = [
        {"role": "system", "content": PERSONA + CAPS + "\n\n" + instruction},
        {"role": "system", "content": mood.hint()},
    ]
    try:
        mem_ctx = memory.context("主动找话题")
    except Exception as e:
        print("[auto_chat] memory ctx fail: %r" % (e,), flush=True)
        mem_ctx = ""
    if mem_ctx:
        messages.append({"role": "system", "content": mem_ctx})
    messages += hist
    messages.append({"role": "user", "content": "（系统触发：请现在主动开口找用户聊一个话题。）"})
    r = HTTP.post(
        chat_url,
        headers={"Authorization": "Bearer " + chat_key, "Content-Type": "application/json"},
        json={"model": chat_model, "messages": messages,
              "temperature": 0.95, "max_tokens": 120},
        timeout=30)
    r.raise_for_status()
    data = r.json()
    reply = re.sub(r"\s+", " ", (data["choices"][0]["message"]["content"] or "")).strip()
    if not reply:
        raise RuntimeError("empty auto chat reply")
    return reply[:120]


def auto_chat_once():
    if not auto_chat_can_deliver(_snapshot()):
        return None
    try:
        reply = generate_auto_chat_reply()
        src = "model"
    except Exception as e:
        print("[auto_chat] gen fail: %r (fallback line)" % (e,), flush=True)
        reply = random.choice(AUTO_CHAT_FALLBACK)
        src = "fallback"
    result = {"ok": 1, "kind": "auto_chat", "action": "none", "text": "", "reply": reply}
    add_tts(result, reply)
    result.pop("_timing", None)
    if not result.get("audios"):
        print("[auto_chat] tts fail (dropped)", flush=True)
        return None
    if not auto_chat_can_deliver(_snapshot()):
        print("[auto_chat] board busy/asleep after tts, dropped", flush=True)
        return None
    with _hist_lock:
        _history.append({"role": "assistant", "content": reply})
        del _history[:-10]
    _push_result(result)
    print("[auto_chat] push (%s) reply=%r" % (src, reply[:60]), flush=True)
    _note_user_activity()
    return reply


def auto_chat_loop():
    next_at = 0.0
    last_mins = None
    while True:
        try:
            cfg = settings.get_auto_chat()
            enabled, mins = bool(cfg["enabled"]), int(cfg["minutes"])
            now = time.time()
            if not enabled:
                next_at, last_mins = 0.0, None
            else:
                if last_mins != mins:
                    last_mins, next_at = mins, now + mins * 60.0
                snap = _snapshot()
                if not auto_chat_can_deliver(snap):
                    next_at = now + mins * 60.0
                else:
                    if next_at <= 0:
                        next_at = now + mins * 60.0
                    interval = mins * 60.0
                    due = max(next_at, _auto_chat_user_ts + interval)
                    if now >= due:
                        auto_chat_once()
                        next_at = time.time() + interval
        except Exception as e:
            print("[auto_chat] loop err: %r" % (e,), flush=True)
        time.sleep(2.0)


def _memory_voice_result(result, parsed, timing=None):
    mode = parsed.get("mode")
    result["kind"] = "memory"
    result["action"] = "none"
    info = {"mode": mode}
    if mode == "add":
        try:
            r = memory.add(parsed.get("kind") or memory.infer_kind(parsed.get("text", "")),
                           parsed.get("text", ""), source="voice")
        except ValueError as e:
            reply = "嗯…这个本小姐没记住：%s。" % e
            info["err"] = str(e)
            result["memory"] = info
            add_tts(result, reply)
            return result
        item = r["item"]
        info["item"] = item
        info["dup"] = bool(r.get("dup"))
        if r.get("dup"):
            reply = "这件事本小姐早就记着呢，不用再提醒一遍。"
        else:
            reply = "好，本小姐记住了：%s。" % item["text"]
            print("[memory] add kind=%s text=%r" % (item["kind"], item["text"]), flush=True)
    elif mode == "list":
        items = memory.list_items()
        info["count"] = len(items)
        if not items:
            reply = "本小姐还没记下关于你的事呢，说记住什么，我就会记住。"
        else:
            shorts = [t["text"][:12] for t in items[:3]]
            more = "等%d件" % len(items) if len(items) > 3 else ""
            reply = "本小姐记着%d件事：%s%s。" % (len(items), "；".join(shorts), more)
    elif mode == "forget":
        q = parsed.get("query", "")
        n = memory.delete_matching(q)
        info["query"] = q
        info["removed"] = n
        if n:
            reply = "好，关于%s的记忆本小姐忘掉了。" % q[:12]
        else:
            reply = "本小姐没找到关于%s的记忆呢。" % q[:12]
    elif mode == "forget_empty":
        reply = "要本小姐忘掉哪件事呀？说得具体一点。"
    elif mode == "clear":
        n = memory.clear()
        info["removed"] = n
        if n:
            reply = "好，本小姐把%d条记忆全忘掉了。" % n
        else:
            reply = "本来就没记什么，没什么好忘的。"
    elif mode == "add_long":
        info["text"] = parsed.get("text", "")
        reply = "这句话太长了，本小姐记不住，说短一点。"
    else:
        reply = "要本小姐记住什么呀？说清楚点。"
    result["memory"] = info
    if mode in ("add", "forget", "clear") and not info.get("err") and not info.get("dup"):
        sync_anniversaries()
    if timing is not None:
        timing["memory"] = 0
    add_tts(result, reply)
    return result


def _nav_result(result, text, timing=None):
    parsed = nav.parse_route(text) or {}
    result["kind"] = "nav"
    timing = timing if timing is not None else {}
    t = time.time()
    city = settings.get_city()
    try:
        info = nav.plan_route(text, city=city)
    except Exception as e:
        print("[nav] fail %r" % (nav.scrub_error(e),), flush=True)
        info = {"ok": False, "mode": parsed.get("mode", ""), "label": parsed.get("label", ""),
                "from": parsed.get("from", ""), "to": parsed.get("to", ""),
                "distance_m": 0, "duration_s": 0, "summary": "", "transfers": None,
                "first_line": "", "lines": [], "roads": [], "cached": False,
                "err": nav.scrub_error(e), "reply": nav.NET_FAIL_LINES[0]}
    timing["nav"] = _ms(t)
    result["nav"] = {k: v for k, v in info.items() if k != "reply"}
    reply = info.get("reply") or nav.NET_FAIL_LINES[0]
    print("[nav] %s->%s mode=%s ok=%s err=%s -> %s" % (
        info.get("from"), info.get("to"), info.get("mode"), info.get("ok"),
        info.get("err", ""), reply[:70]), flush=True)
    add_tts(result, reply)
    return result


def process_text(text, playing=False, sleeping=False, timing=None, web=False):
    global _last_song
    _note_user_activity()
    text = to_simplified((text or "").strip())
    timing = timing if timing is not None else {}
    result = {"ok": 1, "text": text, "action": "none", "audios": [], "_timing": timing}
    if not text:
        if sleeping:
            result["kind"] = "ignored"
            result["action"] = "ignore"
            return result
        result["kind"] = "empty"
        add_tts(result, random.choice(CANNED["empty"]))
        return result

    compact = text.replace(" ", "")

    if sleeping:
        if is_wake_text(text):
            result["kind"] = "wake"
            result["action"] = "wake"
            add_tts(result, random.choice(CANNED["wake"]))
            return result
        result["kind"] = "ignored"
        result["action"] = "ignore"
        return result

    if any(k in compact for k in SLEEP_TRIGGERS):
        result["kind"] = "sleep"
        result["action"] = "sleep"
        add_tts(result, random.choice(CANNED["sleep"]))
        return result

    if _is_stop_command(text):
        result["kind"] = "control"
        result["action"] = "stop_song"
        add_tts(result, random.choice(CANNED["stop"] if playing else CANNED["not_playing"]))
        return result

    if any(k in compact for k in VOL_UP_TRIGGERS):
        result["kind"] = "control"
        with _state_lock:
            cur = _vol_adj
        if cur >= 100:
            result["action"] = "none"
            add_tts(result, random.choice(CANNED["vol_max"]))
        else:
            result["action"] = "vol_up"
            add_tts(result, random.choice(CANNED["vol_up"]))
        return result

    if any(k in compact for k in VOL_DOWN_TRIGGERS):
        result["kind"] = "control"
        with _state_lock:
            cur = _vol_adj
        if cur <= 0:
            result["action"] = "none"
            add_tts(result, random.choice(CANNED["vol_min"]))
        else:
            result["action"] = "vol_down"
            add_tts(result, random.choice(CANNED["vol_down"]))
        return result

    if any(k in compact for k in NEXT_TRIGGERS):
        songs = list_songs()
        if not songs:
            result["kind"] = "chat"
            add_tts(result, random.choice(CANNED["no_song"]))
            return result
        others = [p for p in songs if p != _last_song]
        pick = random.choice(others or songs)
        result = _song_result(result, pick)
        result["reply"] = "换一首，" + result["reply"]
        return result

    off_hit = any(k in compact for k in LAMP_OFF)
    on_hit = any(k in compact for k in LAMP_ON)

    if off_hit or on_hit:
        action = "lamp_off" if off_hit else "lamp_on"
        result["action"] = action
        result["kind"] = "command"
        add_tts(result, random.choice(CANNED[action]))
        return result

    g = games.parse_trigger(text)
    if g:
        return _game_result(result, g, timing)
    g = games.handle_input(text)
    if g:
        return _game_result(result, g, timing)

    rp = reminders.parse_voice(text)
    if rp:
        return _reminder_voice_result(result, rp, timing)

    spec = song_specials.match(text)
    if spec is not None:
        pick = find_song(spec["song"])
        if pick is not None:
            return _special_song_result(result, spec, pick)
        result["kind"] = "song_missing"
        add_tts(result, random.choice(CANNED["song_missing"]))
        result["song_query"] = spec["song"]
        return result

    song = parse_song(text)
    if song is not None:
        songs = list_songs()
        if not songs:
            result["kind"] = "chat"
            add_tts(result, random.choice(CANNED["no_song"]))
            return result
        if song[0] == "random":
            pick = random.choice(songs)
        else:
            pick = find_song(song[1])
            if pick is None:
                result["kind"] = "song_missing"
                add_tts(result, random.choice(CANNED["song_missing"]))
                result["song_query"] = song[1]
                return result
        return _song_result(result, pick)

    lmode = _ledger_mode(text)
    if lmode == "query":
        return _ledger_query_result(result)
    if lmode == "record":
        if not ledger.parse_expense(text).get("ok"):
            mp = memory.parse_voice(text)
            if mp:
                return _memory_voice_result(result, mp, timing)
        return _ledger_add_result(result, text, "web" if web else "voice")

    cq = clock_qa.answer(text)
    if cq:
        c_intent, c_reply, c_data = cq
        result["kind"] = "time" if c_intent == "time" else "calendar"
        result["clock"] = c_data
        add_tts(result, c_reply)
        return result

    if travel.parse_region_query(text):
        city = settings.get_city()
        result["kind"] = "region"
        result["region"] = {"city": city, "area": travel.area_of(city) or "通用"}
        add_tts(result, travel.region_reply(city))
        return result

    if travel.parse_travel(text):
        city = settings.get_city()
        t_tr = time.time()
        rec = travel.recommend(city, text=text)
        timing["travel"] = _ms(t_tr)
        result["kind"] = "travel"
        result["travel"] = {k: v for k, v in rec.items() if k != "reply"}
        print("[travel] origin=%s area=%s prefs=%s picks=%s" % (
            rec["origin"], rec["area"], rec["prefs"], [x["name"] for x in rec["spots"]]), flush=True)
        add_tts(result, rec["reply"])
        return result

    if nav.parse_route(text):
        return _nav_result(result, text, timing)

    sw = _city_switch_intent(text)
    if sw:
        explicit, city = sw
        if city:
            loc = None
            try:
                loc = weather.geocode(city)
            except Exception as e:
                print("[city] geo fail: %r" % (e,), flush=True)
            if loc:
                saved = settings.set_city(city)
                result["kind"] = "settings"
                result["city"] = saved
                result["region"] = {"city": saved, "area": travel.area_of(saved) or "通用",
                                    "resolved": loc[0]}
                add_tts(result, "好，本小姐记住了，你现在在%s，以后天气和出门玩都按这儿来，想换随时说。" % saved)
                return result
            if explicit:
                result["kind"] = "settings"
                add_tts(result, "本小姐现在查不到「%s」这个地方，检查下网络或换个城市名再试试。"
                        % city[:10])
                return result

    if _weather_mode(text):
        return _weather_result(result, text, timing)

    mp = memory.parse_voice(text)
    if mp:
        return _memory_voice_result(result, mp, timing)

    sr = _search_result(result, text, timing)
    if sr is not None:
        return sr

    shift = _mood_shift(text)
    mood.add(shift if shift else 1)
    result["mood"] = mood.get()
    t_llm = time.time()
    try:
        reply = clean_for_tts(qwen_reply(text, extra_system=WEB_CAPS if web else None,
                                         max_tokens=160 if web else None),
                              limit=100 if web else 120)
        result["kind"] = "chat"
    except Exception as e:
        print("[qwen] fail: %r" % (e,), flush=True)
        result["llm_err"] = str(e)[:160]
        reply = random.choice(CANNED["fallback"])
        result["kind"] = "chat_fallback"
    timing["llm"] = _ms(t_llm)
    if result["kind"] == "chat":
        try:
            added = memory.auto_extract(text, source="chat")
            if added:
                result["memory"] = {"auto": added}
                sync_anniversaries()
                print("[memory] auto +%d %s" % (len(added), added), flush=True)
        except Exception as e:
            print("[memory] auto fail: %r" % (e,), flush=True)
        add_tts_chat(result, reply, timing,
                     followup=(not web and not playing and not sleeping))
    else:
        add_tts(result, reply)
    return result


# ---------------------------------------------------------------- board <-> web hub
def _touch_board(ip=""):
    global _last_board, _board_ip
    with _state_lock:
        _last_board = time.time()
        if ip:
            _board_ip = ip


def _playing_active():
    with _play_lock:
        pn = _playing_name
        until = _playing_until
        bp = _board_playing
        bts = _board_playing_ts
    if not pn:
        return None
    now = time.time()
    if bts and now - bts < 8.0 and bp:
        return pn
    if until and now <= until:
        return pn
    return None


def _apply_action_state(result):
    global _sleeping, _lamp, _playing_name, _playing_until, _board_playing, _vol_adj
    act = result.get("action")
    if not act:
        return
    if act in ("stop_song", "play_song", "sleep"):
        with _play_lock:
            _playing_name = None
            _playing_until = 0.0
            _board_playing = False
    with _state_lock:
        if act == "sleep":
            _sleeping = True
        elif act == "wake":
            _sleeping = False
        elif act == "lamp_on":
            _lamp = 1
        elif act == "lamp_off":
            _lamp = 0
        elif act == "vol_up":
            _vol_adj = min(100, _vol_adj + VOL_STEP_REMOTE)
        elif act == "vol_down":
            _vol_adj = max(0, _vol_adj - VOL_STEP_REMOTE)
        elif act == "vol_set":
            try:
                _vol_adj = max(0, min(100, (int(result.get("vol")) // 5) * 5))
            except (TypeError, ValueError):
                pass


def _snapshot():
    pn = _playing_active()
    with _outbox_lock:
        qn = len(_outbox)
    with _state_lock:
        return {"online": (time.time() - _last_board) < BOARD_TIMEOUT,
                "board_ip": _board_ip, "playing": pn,
                "song": (_last_song.stem if (pn and _last_song) else None),
                "queued": qn, "sleeping": _sleeping, "lamp": _lamp, "vol": _vol_adj}


def _push_result(result):
    payload = {k: v for k, v in result.items() if k != "_timing"}
    with _outbox_lock:
        _outbox.append({"ts": time.time(), "result": payload})
        del _outbox[:-20]


def _pop_outbox():
    now = time.time()
    with _outbox_lock:
        while _outbox:
            item = _outbox.pop(0)
            if now - item["ts"] <= OUTBOX_TTL:
                return item["result"]
    return None


# ---------------------------------------------------------------- streaming voice
STREAM_MIN_BYTES = 3200           # shorter streams are treated as noise (<0.1 s)
STREAM_EARLY_MIN_BYTES = 11200    # 0.35 s of audio before early ASR is worth starting
STREAM_EARLY_QUIET_MS = 125       # trailing quiet that marks end-of-speech early
STREAM_EARLY_TAIL_BYTES = 9600    # 0.3 s: early snapshot may be shorter than final by this


def _pcm_wav_bytes(pcm):
    n = len(pcm)
    hdr = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", n + 36, b"WAVE", b"fmt ", 16,
                      1, 1, 16000, 32000, 2, 16, b"data", n)
    return hdr + bytes(pcm)


# ---------------------------------------------------------------- HTTP server
class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        msg = fmt % args
        if "/cmd" in msg:
            return
        print("[http] %s - %s" % (self.address_string(), msg), flush=True)

    def _send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, fp):
        size = fp.stat().st_size
        try:
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(size))
            self.end_headers()
            with fp.open("rb") as f:
                while True:
                    chunk = f.read(16384)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            print("[http] client closed during %s" % fp.name, flush=True)

    def _send_html(self, html):
        body = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_static(self, fp):
        mime = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
                ".js": "application/javascript; charset=utf-8", ".png": "image/png",
                ".jpg": "image/jpeg", ".svg": "image/svg+xml", ".ico": "image/x-icon",
                ".json": "application/json; charset=utf-8"}
        body = fp.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mime.get(fp.suffix.lower(), "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        global _playing_name, _playing_until, _last_played_name, _board_playing
        global _board_playing_ts, _sleeping, _lamp, _vol_adj
        u = urlparse(self.path)
        if u.path in ("/", "/index.html"):
            fp = WEB_DIR / "index.html"
            if fp.is_file():
                self._send_static(fp)
            else:
                self._send_html(CONTROL_HTML)
        elif u.path.startswith("/web/"):
            name = os.path.basename(u.path)
            fp = WEB_DIR / name
            if name and fp.is_file():
                self._send_static(fp)
            else:
                self._send_json({"ok": 0, "err": "not found"}, 404)
        elif u.path == "/status":
            ip = local_ip()
            names = [p.stem for p in list_songs()]
            snap = _snapshot()
            ci = chat_info()
            self._send_json({"ok": 1, "msg": "brain", "ip": ip, "port": PORT,
                             "model": ci["chat_model"], **ci, "songs": len(names),
                             "song_names": names, "music_dir": settings.get_music_dir(),
                             "city": settings.get_city(),
                             "weather": widgets.weather_cat(), "voice": tts_voice(),
                             "mood": mood.get(), "mood_level": mood.level(), **snap})
        elif u.path == "/history":
            with _hist_lock:
                msgs = list(_history)
            self._send_json({"ok": 1, "messages": msgs})
        elif u.path == "/ledger/summary":
            self._send_json({"ok": 1, **ledger.summary()})
        elif u.path == "/reminders":
            self._send_json({"ok": 1, "now": time.time(),
                             "today": time.strftime("%Y-%m-%d"),
                             "hhmm": time.strftime("%H:%M"),
                             "tasks": reminders.list_tasks(), "brief": reminders.brief()})
        elif u.path == "/memory":
            items = memory.list_items()
            self._send_json({"ok": 1, "items": items, "count": len(items),
                             "kinds": memory.KIND_LABEL})
        elif u.path == "/settings":
            ci = chat_info()
            self._send_json({"ok": 1, **settings.get_all(),
                             "auto_chat": settings.get_auto_chat(),
                             "voices": list(TTS_VOICES),
                             "default_voice": TTS_VOICE, "tts_model": TTS_MODEL,
                             "model": ci["chat_model"], **ci})
        elif u.path == "/persona":
            self._send_json({"ok": 1, "text": PERSONA, "default": DEFAULT_PERSONA})
        elif u.path == "/hello":
            _touch_board(self.client_address[0])
            with _state_lock:
                _sleeping = False
                _lamp = 0
            with _outbox_lock:
                _outbox.clear()
            print("[hello] board from %s" % self.client_address[0], flush=True)
            _ck, _cu, _cm, _pn, _pv = chat_config()
            self._send_json({"ok": 1, "msg": "hello", "model": _cm})
        elif u.path == "/cmd":
            _touch_board(self.client_address[0])
            item = _pop_outbox()
            qs = parse_qs(u.query)
            try:
                with _state_lock:
                    if "vol" in qs:
                        _vol_adj = max(0, min(100, int(qs["vol"][0])))
                    if item is None:
                        if "sleep" in qs:
                            _sleeping = qs["sleep"][0] == "1"
                        if "lamp" in qs:
                            _lamp = 1 if qs["lamp"][0] == "1" else 0
            except (ValueError, IndexError):
                pass
            if "playing" in qs:
                bp = qs["playing"][0] == "1"
                act = ((item or {}).get("result") or {}).get("action") if item else None
                now = time.time()
                with _play_lock:
                    if bp and act not in ("stop_song", "sleep", "play_song"):
                        _board_playing = True
                        _board_playing_ts = now
                        if _playing_name:
                            _playing_until = max(_playing_until, now + 8.0)
                        elif _last_played_name:
                            _playing_name = _last_played_name
                            _playing_until = now + 8.0
                    else:
                        _board_playing = False
                        _board_playing_ts = now
                        _playing_name = None
                        _playing_until = 0.0
            self._send_json({"ok": 1, "text": "", "result": item, "widgets": widgets.snapshot()})
        elif u.path.startswith("/audio/"):
            name = os.path.basename(u.path)
            fp = CACHE / name
            if fp.is_file():
                is_song = name.startswith("song_")
                if is_song:
                    try:
                        dur = max(0.0, (fp.stat().st_size - 44) / 32000.0)
                    except OSError:
                        dur = 0.0
                    with _play_lock:
                        _playing_name = name
                        _last_played_name = name
                        _playing_until = time.time() + dur + 5.0
                t_audio = time.time()
                try:
                    self._send_file(fp)
                finally:
                    if not is_song:
                        print("[perf] audio %s %dKB %dms" % (
                            name, fp.stat().st_size // 1024, _ms(t_audio)), flush=True)
            else:
                self._send_json({"ok": 0, "err": "no such audio"}, 404)
        elif u.path.count("/") == 1 and (WEB_DIR / u.path[1:]).is_file():
            self._send_static(WEB_DIR / u.path[1:])
        else:
            self._send_json({"ok": 0, "err": "not found"}, 404)

    @staticmethod
    def _query_flags(u):
        qs = parse_qs(u.query)
        playing = qs.get("playing", [""])[0] in ("1", "true", "yes")
        sleeping = qs.get("mode", [""])[0] in ("sleep", "sleeping")
        return playing, sleeping

    @staticmethod
    def _read_text(body):
        try:
            obj = json.loads(body.decode("utf-8"))
            if isinstance(obj, dict):
                return obj.get("text", "")
        except Exception:
            pass
        return body.decode("utf-8", "ignore")

    def do_POST(self):
        global _vol_adj
        u = urlparse(self.path)
        try:
            n = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            n = 0
        body = self.rfile.read(n) if n > 0 else b""
        t0 = time.time()
        try:
            playing, sleeping = self._query_flags(u)
            timing = {}
            if u.path == "/voice":
                result = self.handle_voice(body, t0, playing, sleeping, timing)
                _apply_action_state(result)
            elif u.path == "/voice/stream":
                result = self.handle_voice_stream(t0, playing, sleeping, timing)
                _apply_action_state(result)
                te = timing.pop("_t_end", None)
                if te is not None:
                    t0 = te          # [perf] brain = after last audio chunk, like /voice
            elif u.path == "/text":
                result = process_text(self._read_text(body), playing=playing,
                                      sleeping=sleeping, timing=timing)
                _apply_action_state(result)
            elif u.path in ("/web/send", "/control"):
                result = self.handle_web(self._read_text(body), timing)
            elif u.path == "/reset":
                reset_history()
                result = {"ok": 1, "msg": "history cleared"}
            elif u.path == "/volume":
                obj = None
                try:
                    obj = json.loads(body.decode("utf-8", "ignore") or "{}")
                except Exception:
                    obj = None
                if not isinstance(obj, dict) or "vol" not in obj:
                    self._send_json({"ok": 0, "err": "格式不对，需要 {\"vol\": 0-100}"}, 400)
                    return
                try:
                    nv = int(round(float(obj.get("vol"))))
                except (TypeError, ValueError):
                    self._send_json({"ok": 0, "err": "音量需要数字"}, 400)
                    return
                nv = max(0, min(100, (nv // 5) * 5))
                with _state_lock:
                    _vol_adj = nv
                _push_result({"ok": 1, "kind": "control", "action": "vol_set", "vol": nv,
                              "text": "", "reply": "", "audios": []})
                online = (time.time() - _last_board) < BOARD_TIMEOUT
                print("[volume] web set %d" % nv, flush=True)
                self._send_json({"ok": 1, "vol": nv, "delivered": online})
                return
            elif u.path.startswith("/reminders/"):
                self.handle_reminders(u.path[len("/reminders/"):], body)
                return
            elif u.path.startswith("/memory/"):
                self.handle_memory(u.path[len("/memory/"):], body)
                return
            elif u.path == "/persona":
                obj = None
                try:
                    obj = json.loads(body.decode("utf-8", "ignore") or "{}")
                except Exception:
                    obj = None
                if not isinstance(obj, dict):
                    self._send_json({"ok": 0, "err": "格式不对，需要 JSON"}, 400)
                    return
                text = DEFAULT_PERSONA if obj.get("reset") else str(obj.get("text") or "")
                try:
                    saved = save_persona(text)
                except ValueError as e:
                    self._send_json({"ok": 0, "err": str(e)}, 400)
                    return
                print("[persona] saved %d chars" % len(saved), flush=True)
                self._send_json({"ok": 1, "text": saved, "len": len(saved),
                                 "default": DEFAULT_PERSONA})
                return
            elif u.path == "/ledger/add":
                try:
                    obj = json.loads(body.decode("utf-8", "ignore") or "{}")
                except Exception:
                    obj = None
                if not isinstance(obj, dict):
                    self._send_json({"ok": 0, "err": "格式不对，需要 JSON"}, 400)
                    return
                item = re.sub(r"\s+", " ", str(obj.get("item") or "")).strip()[:24]
                try:
                    amount = round(float(obj.get("amount")), 2)
                except (TypeError, ValueError):
                    amount = 0
                if not item:
                    self._send_json({"ok": 0, "err": "请填写花销项目"}, 400)
                    return
                if not (0 < amount <= 10000000):
                    self._send_json({"ok": 0, "err": "金额不对"}, 400)
                    return
                cat = str(obj.get("category") or "").strip()
                valid_cats = {c for c, _ in ledger.CATEGORY_KEYWORDS} | {"其他"}
                if cat not in valid_cats:
                    cat = ledger.categorize(item)
                entry, total = ledger.add_entry(item, cat, amount, src="web")
                mood.add(2)
                print("[ledger] web add %s %s %s total=%s" % (item, cat, amount, total), flush=True)
                self._send_json({"ok": 1, "entry": entry, "mood": mood.get(),
                                 "summary": ledger.summary()})
                return
            elif u.path == "/ledger/delete":
                try:
                    obj = json.loads(body.decode("utf-8", "ignore") or "{}")
                except Exception:
                    obj = None
                if not isinstance(obj, dict):
                    self._send_json({"ok": 0, "err": "格式不对，需要 JSON"}, 400)
                    return
                if not ledger.delete_entry(obj.get("ts")):
                    self._send_json({"ok": 0, "err": "没找到这笔记录"}, 404)
                    return
                print("[ledger] web delete ts=%s" % obj.get("ts"), flush=True)
                self._send_json({"ok": 1, "summary": ledger.summary()})
                return
            elif u.path in ("/settings", "/city"):
                raw = body.decode("utf-8", "ignore").strip()
                obj = None
                try:
                    obj = json.loads(raw)
                except Exception:
                    obj = None
                city = ""
                voice = None
                music_dir = None
                auto_enabled = None
                auto_minutes = None
                auto_in = None
                if isinstance(obj, dict):
                    city = str(obj.get("city") or "").strip()
                    if "voice" in obj:
                        voice = str(obj.get("voice") or "").strip()
                    if "music_dir" in obj:
                        music_dir = str(obj.get("music_dir") or "").strip()
                    if isinstance(obj.get("auto_chat"), dict):
                        auto_in = obj.get("auto_chat")
                        if "enabled" in auto_in:
                            auto_enabled = bool(auto_in.get("enabled"))
                        if "minutes" in auto_in:
                            auto_minutes = auto_in.get("minutes")
                    else:
                        if "auto_chat_enabled" in obj:
                            auto_enabled = bool(obj.get("auto_chat_enabled"))
                        if "auto_chat_minutes" in obj:
                            auto_minutes = obj.get("auto_chat_minutes")
                else:
                    city = raw
                auto_has = auto_enabled is not None or auto_minutes is not None
                if voice is not None and voice not in TTS_VOICES:
                    self._send_json({"ok": 0, "err": "不支持的音色"}, 400)
                    return
                if not city and voice is None and music_dir is None and not auto_has:
                    self._send_json({"ok": 0, "err": "缺少城市名、音色、音乐文件夹或自主聊天设置"}, 400)
                    return
                if auto_minutes is not None:
                    try:
                        auto_minutes = int(round(float(auto_minutes)))
                    except (TypeError, ValueError):
                        self._send_json({"ok": 0, "err": "自主聊天间隔需要 1–180 分钟"}, 400)
                        return
                    if auto_minutes < 1 or auto_minutes > 180:
                        self._send_json({"ok": 0, "err": "自主聊天间隔需要 1–180 分钟"}, 400)
                        return
                if music_dir is not None:
                    if len(music_dir) > 300:
                        self._send_json({"ok": 0, "err": "音乐文件夹路径太长了"}, 400)
                        return
                    parts = _parse_music_dirs(music_dir)
                    bad = [x for x in parts if not _music_dir_path(x).is_dir()]
                    if bad:
                        self._send_json({"ok": 0, "err": "音乐文件夹不存在：%s" % bad[0][:80]}, 400)
                        return
                    music_dir = ";".join(parts)
                resolved = None
                if city:
                    city = _clean_city(city)
                    if not city:
                        self._send_json({"ok": 0, "err": "城市名不对（要 2~8 个汉字）"}, 400)
                        return
                    loc = None
                    try:
                        loc = weather.geocode(city)
                    except Exception:
                        loc = None
                    if not loc:
                        self._send_json({"ok": 0, "err": "没找到这个城市"}, 400)
                        return
                    saved = settings.set_city(city)
                    resolved = loc[0]
                if voice is not None:
                    settings.set_voice(voice)
                if music_dir is not None:
                    settings.set_music_dir(music_dir)
                    invalidate_song_cache()
                if auto_has:
                    settings.set_auto_chat(auto_enabled, auto_minutes)
                songs = list_songs(force=music_dir is not None)
                names = [p.stem for p in songs]
                self._send_json({"ok": 1, "city": settings.get_city(),
                                 "voice": tts_voice(), "resolved": resolved,
                                 "music_dir": settings.get_music_dir(),
                                 "auto_chat": settings.get_auto_chat(),
                                 "songs": len(names), "song_names": names,
                                 "voices": list(TTS_VOICES),
                                 "settings": settings.get_all()})
                return
            else:
                self._send_json({"ok": 0, "err": "not found"}, 404)
                return
            result.pop("_timing", None)
            if timing:
                timing["brain"] = _ms(t0)
                result["timing"] = timing
                print("[perf] kind=%s %s" % (
                    result.get("kind"),
                    " ".join("%s=%s" % (k, v) for k, v in timing.items())), flush=True)
            print("[done] %.2fs kind=%s text=%r reply=%r action=%s audios=%d" % (
                time.time() - t0, result.get("kind"), result.get("text"),
                result.get("reply"), result.get("action"), len(result.get("audios", []))),
                flush=True)
            self._send_json(result)
        except Exception as e:
            import traceback
            traceback.print_exc()
            self._send_json({"ok": 0, "err": repr(e)[:200]}, 500)

    def handle_web(self, raw_text, timing):
        text = to_simplified((raw_text or "").strip())
        pn = _playing_active()
        with _state_lock:
            sleeping = _sleeping
        result = process_text(text, playing=bool(pn), sleeping=sleeping,
                              timing=timing, web=True)
        act = result.get("action")
        online = _snapshot()["online"]
        delivered = False
        if act != "ignore" and result.get("ok") and online:
            _push_result(result)
            delivered = True
        _apply_action_state(result)
        result["online"] = online
        result["delivered"] = delivered
        result["playing"] = pn
        result["queued"] = 1 if delivered and pn else 0
        result["state"] = _snapshot()
        return result

    def handle_reminders(self, action, body):
        snap = _snapshot()
        online = bool(snap["online"])
        sleeping = bool(snap["sleeping"])
        if action == "push":
            raw = body.decode("utf-8", "ignore").strip()
            obj = None
            try:
                obj = json.loads(raw)
            except Exception:
                obj = None
            if isinstance(obj, dict):
                text = re.sub(r"\s+", " ", str(obj.get("text") or "")).strip()[:200]
                screen = str(obj.get("screen") or "").strip().lower()
            else:
                text = re.sub(r"\s+", " ", raw).strip()[:200]
                screen = ""
            if screen not in reminders.SCREENS:
                self._send_json({"ok": 0, "err": "屏幕表情不在支持列表里"}, 400)
                return
            if not text:
                self._send_json({"ok": 0, "err": "缺少播报内容"}, 400)
                return
            result = {"ok": 1, "kind": "push", "action": "none", "text": text[:20], "reply": text}
            if screen:
                result["screen"] = screen
            add_tts(result, text)
            result.pop("_timing", None)
            delivered = bool(result.get("audios")) and online and not sleeping
            if delivered:
                _push_result(result)
            print("[push] %r screen=%s delivered=%s online=%s sleeping=%s" % (
                text[:40], screen or "-", delivered, online, sleeping), flush=True)
            self._send_json({"ok": 1, "reply": text, "audios": result.get("audios", []),
                             "screen": screen, "delivered": delivered,
                             "online": online, "sleeping": sleeping})
            return
        obj = None
        try:
            obj = json.loads(body.decode("utf-8", "ignore") or "{}")
        except Exception:
            obj = None
        if not isinstance(obj, dict):
            self._send_json({"ok": 0, "err": "格式不对，需要 JSON"}, 400)
            return
        try:
            if action == "add":
                task = reminders.add_task(obj)
                print("[reminder] add %s kind=%s" % (task["id"], task["kind"]), flush=True)
                self._send_json({"ok": 1, "task": task, "tasks": reminders.list_tasks()})
            elif action == "update":
                tid = str(obj.get("id") or "")
                patch = {k: v for k, v in obj.items() if k != "id"}
                task = reminders.update_task(tid, patch)
                if task is None:
                    self._send_json({"ok": 0, "err": "没找到这条提醒"}, 404)
                    return
                print("[reminder] update %s %s" % (tid, patch), flush=True)
                self._send_json({"ok": 1, "task": task, "tasks": reminders.list_tasks()})
            elif action == "delete":
                tid = str(obj.get("id") or "")
                if not reminders.delete_task(tid):
                    self._send_json({"ok": 0, "err": "没找到这条提醒"}, 404)
                    return
                print("[reminder] delete %s" % tid, flush=True)
                self._send_json({"ok": 1, "tasks": reminders.list_tasks()})
            elif action == "dismiss":
                tid = str(obj.get("id") or "")
                task = reminders.dismiss(tid)
                if task is None:
                    self._send_json({"ok": 0, "err": "没找到这条提醒"}, 404)
                    return
                print("[reminder] dismiss %s" % tid, flush=True)
                self._send_json({"ok": 1, "task": task, "tasks": reminders.list_tasks()})
            elif action == "fire":
                tid = str(obj.get("id") or "")
                task = reminders.get_task(tid)
                if task is None:
                    self._send_json({"ok": 0, "err": "没找到这条提醒"}, 404)
                    return
                if task.get("kind") == "once" and task.get("fired"):
                    self._send_json({"ok": 0, "err": "这条一次性提醒已经响过了，重新设一个吧"}, 400)
                    return
                reply = reminders.pick_line(task)
                result = {"ok": 1, "kind": "reminder", "action": "none",
                          "text": task.get("title") or "提醒", "reply": reply,
                          "reminder": {"id": task.get("id"), "kind": task.get("kind"),
                                       "title": task.get("title"), "manual": True}}
                sc = reminders.pick_screen(task)
                if sc:
                    result["screen"] = sc
                add_tts(result, reply)
                result.pop("_timing", None)
                delivered = bool(result.get("audios")) and online and not sleeping
                if delivered:
                    _push_result(result)
                print("[reminder] fire %s manual delivered=%s reply=%r" % (
                    tid, delivered, reply), flush=True)
                result["delivered"] = delivered
                result["online"] = online
                result["sleeping"] = sleeping
                self._send_json(result)
            else:
                self._send_json({"ok": 0, "err": "not found"}, 404)
        except ValueError as e:
            self._send_json({"ok": 0, "err": str(e)}, 400)

    def handle_memory(self, action, body):
        try:
            obj = json.loads(body.decode("utf-8", "ignore") or "{}")
        except Exception:
            obj = None
        if not isinstance(obj, dict):
            self._send_json({"ok": 0, "err": "格式不对，需要 JSON"}, 400)
            return
        try:
            if action == "add":
                kind = str(obj.get("kind") or "").strip().lower()
                r = memory.add(kind or memory.infer_kind(str(obj.get("text") or "")),
                               str(obj.get("text") or ""), source="web")
                item = r["item"]
                sync_anniversaries()
                print("[memory] web add id=%s kind=%s text=%r dup=%s" % (
                    item["id"], item["kind"], item["text"], r.get("dup")), flush=True)
                self._send_json({"ok": 1, "item": item, "dup": bool(r.get("dup")),
                                 "items": memory.list_items(), "count": memory.count()})
            elif action == "update":
                patch = {k: v for k, v in obj.items() if k in ("kind", "text")}
                item = memory.update(obj.get("id"), patch)
                if item is None:
                    self._send_json({"ok": 0, "err": "没找到这条记忆"}, 404)
                    return
                sync_anniversaries()
                self._send_json({"ok": 1, "item": item,
                                 "items": memory.list_items(), "count": memory.count()})
            elif action == "delete":
                if not memory.delete(obj.get("id")):
                    self._send_json({"ok": 0, "err": "没找到这条记忆"}, 404)
                    return
                sync_anniversaries()
                print("[memory] web delete id=%s" % obj.get("id"), flush=True)
                self._send_json({"ok": 1, "items": memory.list_items(), "count": memory.count()})
            elif action == "clear":
                n = memory.clear()
                sync_anniversaries()
                print("[memory] web clear removed=%d" % n, flush=True)
                self._send_json({"ok": 1, "removed": n, "items": [], "count": 0})
            else:
                self._send_json({"ok": 0, "err": "not found"}, 404)
        except ValueError as e:
            self._send_json({"ok": 0, "err": str(e)}, 400)

    def handle_voice(self, body, t0, playing=False, sleeping=False, timing=None):
        if len(body) < 44:
            return {"ok": 0, "err": "empty body"}
        _touch_board(self.client_address[0])
        wav_path = CACHE / "last_voice.wav"
        wav_path.write_bytes(body)
        t1 = time.time()
        text = transcribe_wav(wav_path, timing, wake=sleeping)
        print("[asr] %.2fs -> %r (%.1fs audio) playing=%d sleeping=%d" % (
            time.time() - t1, text, max(0.0, (len(body) - 44) / 32000.0),
            1 if playing else 0, 1 if sleeping else 0), flush=True)
        result = process_text(text, playing=playing, sleeping=sleeping, timing=timing)
        return result

    def handle_voice_stream(self, t0, playing=False, sleeping=False, timing=None):
        """Chunked raw PCM from the board while it is still recording.

        Removes the whole-WAV upload from the critical path and starts ASR as
        soon as the trailing quiet begins (the board keeps sending its 250 ms
        tail before the final 0-chunk), so cloud/local are already running when
        the utterance actually ends.
        """
        timing = timing if timing is not None else {}
        rfile = self.rfile
        pcm = bytearray()
        peak = 0
        quiet_ms = 0
        early = {"q": None, "box": None, "len": 0, "path": None}
        early_seq = [0]

        def _drop_early():
            early.update({"q": None, "box": None, "len": 0, "path": None})

        def _start_early(n):
            for old in CACHE.glob("early_*.wav"):
                try:
                    old.unlink()
                except OSError:
                    pass
            early_seq[0] += 1
            p = CACHE / ("early_%d.wav" % (early_seq[0],))
            try:
                p.write_bytes(_pcm_wav_bytes(pcm[:n]))
            except Exception:
                return
            box = {}
            q = queue.Queue()

            def _job():
                try:
                    q.put((transcribe_wav(p, box, wake=sleeping), None))
                except Exception as e:
                    q.put((None, e))
            threading.Thread(target=_job, daemon=True).start()
            early.update({"q": q, "box": box, "len": n, "path": p})

        t_first = None
        while True:
            line = rfile.readline(64)
            if not line:
                break
            line = line.strip()
            if b";" in line:
                line = line.split(b";", 1)[0].strip()
            try:
                size = int(line, 16)
            except ValueError:
                break
            if size <= 0:
                while True:
                    tr = rfile.readline(64)
                    if not tr or tr in (b"\r\n", b"\n"):
                        break
                break
            data = rfile.read(size)
            if not data:
                break
            rfile.readline(4)                # CRLF after chunk data
            if t_first is None:
                t_first = time.time()
            pcm += data
            n_s = len(data) // 2
            if n_s:
                a = array("h")
                a.frombytes(data[:n_s * 2])
                s2 = 0
                for v in a:
                    s2 += v * v
                rms = int(math.sqrt(s2 / n_s))
                if rms > peak:
                    peak = rms
                if rms < max(500, peak * 18 // 100) and len(pcm) >= 6400:
                    quiet_ms += 25
                else:
                    quiet_ms = 0
                    if early["q"] is not None:
                        _drop_early()        # speech resumed; snapshot is stale
                if (early["q"] is None and quiet_ms >= STREAM_EARLY_QUIET_MS
                        and len(pcm) >= STREAM_EARLY_MIN_BYTES):
                    _start_early(len(pcm))
        t_end = time.time()
        timing["stream"] = _ms(t0)
        timing["_t_end"] = t_end
        if len(pcm) < STREAM_MIN_BYTES:
            return {"ok": 0, "err": "empty stream"}
        _touch_board(self.client_address[0])
        wav_path = CACHE / "last_voice.wav"
        wav_path.write_bytes(_pcm_wav_bytes(pcm))
        text = ""
        early_used = False
        if early["q"] is not None and early["len"] >= len(pcm) - STREAM_EARLY_TAIL_BYTES:
            wait_s = (ASR_WAKE_MS if sleeping else ASR_HEDGE_MS) / 1000.0 + 3.0
            try:
                out, err = early["q"].get(timeout=wait_s)
            except queue.Empty:
                out, err = None, "timeout"
            if err is None and out is not None:
                text = out
                early_used = True
                timing.update(early["box"])
                timing["early"] = 1
                try:
                    early["path"].unlink()
                except OSError:
                    pass
            elif err is not None:
                print("[asr] early fail: %r" % (err,), flush=True)
        if not early_used:
            text = transcribe_wav(wav_path, timing, wake=sleeping)
        timing["wait"] = max(0, _ms(t_end))
        print("[asr] %.2fs -> %r (%.1fs audio, stream %.2fs, early=%d) playing=%d sleeping=%d" % (
            time.time() - t_end, text, len(pcm) / 32000.0,
            timing.get("stream", 0) / 1000.0, 1 if early_used else 0,
            1 if playing else 0, 1 if sleeping else 0), flush=True)
        result = process_text(text, playing=playing, sleeping=sleeping, timing=timing)
        return result


CONTROL_HTML = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>小千千控制台</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{font-family:system-ui,'Microsoft YaHei',sans-serif;background:#1b1220;color:#f4e9f7;margin:0;padding:24px;display:flex;justify-content:center}
.box{width:100%;max-width:520px}
h1{font-size:22px;margin:0 0 6px;color:#ffb3d1}
.st{font-size:13px;color:#b9a6c4;margin-bottom:18px}
form{display:flex;gap:8px}
input{flex:1;padding:12px 14px;border-radius:12px;border:1px solid #5a3f6b;background:#2a1c33;color:#fff;font-size:16px;outline:none}
input:focus{border-color:#ff8ec0}
button{padding:0 20px;border:none;border-radius:12px;background:#ff6fae;color:#2a1020;font-weight:700;font-size:16px;cursor:pointer}
.out{margin-top:16px;padding:12px 14px;border-radius:12px;background:#2a1c33;min-height:44px;white-space:pre-wrap;font-size:15px}
audio{margin-top:12px;width:100%}
.hint{margin-top:14px;font-size:12px;color:#9a88a6;line-height:1.6}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}
.chip{padding:6px 12px;border-radius:999px;background:#3a2745;font-size:13px;cursor:pointer;user-select:none}
.chip:hover{background:#54335f}
</style></head><body><div class="box">
<h1>小千千控制台</h1>
<div class="st" id="st">连接中…</div>
<form id="f"><input id="t" autocomplete="off" placeholder="输入提示词，例如：下一首 / 别放了 / 大声点 / 讲个笑话"><button>发送</button></form>
<div class="chips" id="chips"></div>
<div class="out" id="out">等待输入…</div>
<audio id="au" controls></audio>
<div class="hint">正在放歌时，发送的内容会交给板子的小千千执行（下一首、别放了、大声点、小声点，或任意聊天提示词），几秒内生效；
没放歌时，这里会直接给出回复并播放语音。也可以直接语音对她说“先去睡觉”，说“醒醒”叫醒她。</div>
</div>
<script>
const $ = id => document.getElementById(id);
const quick = ['下一首','别放了','大声点','小声点','随便放首歌','先去睡觉','醒醒'];
quick.forEach(q => { const c = document.createElement('div'); c.className='chip'; c.textContent=q;
  c.onclick = () => { $('t').value = q; $('f').requestSubmit(); }; $('chips').appendChild(c); });
async function refresh(){
  try{ const j = await (await fetch('/status')).json();
    $('st').textContent = '状态：' + (j.playing ? '正在放歌' : '空闲') + (j.queued ? ' · 待执行 ' + j.queued : '') + ' · 大脑 ' + j.ip + ':' + j.port;
  }catch(e){ $('st').textContent = '连接不到大脑'; }
}
$('f').onsubmit = async e => {
  e.preventDefault();
  const text = $('t').value.trim(); if(!text) return;
  $('t').value = ''; $('out').textContent = '…';
  try{
    const j = await (await fetch('/control', {method:'POST', headers:{'Content-Type':'text/plain; charset=utf-8'}, body:text})).json();
    if(j.queued){ $('out').textContent = '已发给小千千：' + j.text + '\n（正在放歌，板子会在几秒内执行）'; }
    else{
      $('out').textContent = (j.reply || JSON.stringify(j)) + (j.error ? ' ' + j.error : '');
      if(j.audios && j.audios.length){ $('au').src = j.audios[0]; $('au').play().catch(()=>{}); }
    }
  }catch(err){ $('out').textContent = '发送失败：' + err; }
  refresh();
};
setInterval(refresh, 2000); refresh();
</script></body></html>"""


def beacon_loop():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    while True:
        try:
            for ip, bcast in broadcast_targets():
                try:
                    s.sendto(("BRAIN:%s" % ip).encode(), (bcast, UDP_PORT))
                except Exception:
                    pass
        except Exception:
            pass
        time.sleep(1.5)


def main():
    print("=" * 56, flush=True)
    print("brain starting", flush=True)
    _ck, _cu, _cm, _pn, _pv = chat_config()
    print("  chat   : %s (%s) | key: %s" % (
        _cm, (_pn or _pv or "legacy"), "loaded" if _ck else "MISSING!"), flush=True)
    print("  voice  : %s | key: %s" % (
        "DashScope", "loaded" if API_KEY else "MISSING!"), flush=True)
    asr_desc = ASR_MODE
    if ASR_MODE != "local" and ASR_HEDGE_MS > 0:
        asr_desc += " + local hedge %dms" % ASR_HEDGE_MS
    print("  asr    : %s (%s) | local: whisper %s on %s beam=%d" % (
        ASR_CLOUD_MODEL, asr_desc, WHISPER_MODEL_NAME, ASR_DEVICE, ASR_BEAM), flush=True)
    print("  tts    : %s voice=%s | ffmpeg: %s" % (TTS_MODEL, tts_voice(), FFMPEG), flush=True)
    songs = list_songs()
    print("  songs  : %s (%d files)" % (SONG_DIR, len(songs)), flush=True)
    print("  listen : %s:%d  (LAN ip %s)" % (BRAIN_HOST, PORT, local_ip()), flush=True)
    print("  beacon : udp %d (board auto-discovers this PC)" % UDP_PORT, flush=True)
    print("  data   : %s" % DATA_DIR, flush=True)
    print("=" * 56, flush=True)

    no_warm = os.environ.get("QIANQIAN_NO_WARM") == "1"
    if os.environ.get("BRAIN_NO_BEACON") != "1":
        threading.Thread(target=beacon_loop, daemon=True).start()
    widgets.start()

    def _warm_asr():
        if ASR_MODE == "local" or ASR_HEDGE_MS > 0:
            try:
                get_whisper()
            except Exception as e:
                print("[asr] warmup fail: %r" % (e,), flush=True)

    if not no_warm:
        threading.Thread(target=_warm_asr, daemon=True).start()

    def _warm():
        for p in list_songs():
            try:
                song_wav(p)
            except Exception as e:
                print("[song] prewarm fail %s: %r" % (p.name, e), flush=True)
        for key, lines in CANNED.items():
            for line in lines:
                try:
                    tts_wav(line)
                except Exception as e:
                    print("[tts] prewarm fail: %r" % (e,), flush=True)
        for line in reminders.all_lines():
            try:
                tts_wav(line)
            except Exception as e:
                print("[tts] reminder prewarm fail: %r" % (e,), flush=True)
        print("[warm] songs + canned + reminder tts ready", flush=True)

    sync_anniversaries()
    if not no_warm:
        threading.Thread(target=_warm, daemon=True).start()
    print("  care   : reminders=%s" % reminders.brief(), flush=True)
    print("  memory : %d items (%s)" % (memory.count(), memory.DB.name), flush=True)
    if not no_warm:
        threading.Thread(target=reminder_loop, daemon=True).start()
        threading.Thread(target=auto_chat_loop, daemon=True).start()
    srv = ThreadingHTTPServer((BRAIN_HOST, PORT), Handler)
    srv.daemon_threads = True
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("bye", flush=True)


if __name__ == "__main__":
    main()
