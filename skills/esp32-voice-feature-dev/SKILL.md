---
name: esp32-voice-feature-dev
description: Add or extend voice features for the 小千千 ESP32-S3 voice companion (PC brain server/brain.py, multi-user portal server/portal.py + accounts.py, standalone server/<feature>.py modules, settings/HTTP APIs for the website/app, auto chat, volume 0–100, ASR prompt hints, persona TTS replies, live brain testing). Use when implementing new spoken skills such as weather/umbrella, reminders, timers, mood, music controls, web-console actions, networking/provisioning, multi-user portal, or bookkeeping-style features in the esp32 xiaoqianqian project.
---

# 小千千语音功能开发流程（brain 端）

在小千千现有「ESP32 板端 + PC 大脑」架构上新增或扩展语音功能的完整套路。记账（A1）与天气/带伞（A2）都是按这套流程做的；完整实录见 [references/weather-ledger-walkthrough.md](references/weather-ledger-walkthrough.md)。

## 何时使用

- 给本仓库 `server/brain.py` 增加新的语音意图（查询类、记录类、设置类、外部 API 类）。
- 需要给未来主控网站预留可配置项（城市、音量、人设等）。
- 需要跑通并验证一条新语音链路（大脑 + 板子 / 网页接口）。
- 搭建环境本身或改板端固件/屏幕不在这里，用同级的 `esp32-voice-companion` skill。

## 核心原则

- **板子只做听/播/灯/屏；智能全在 PC 大脑。** 能只改 `server/` 就不动 `firmware_mp/`。
- **先硬后软：** 明确指令（记账、天气、城市切换）用规则路由 + 预置/模板话术，不走 LLM，延迟低且结果稳定；其余才落到人设 LLM。
- **每个功能一个独立模块** `server/<feature>.py`，`brain.py` 只负责识别、路由、组装结果（`kind` / `action` / `audios`）。
- **外部 API 免 Key 优先、缓存优先、超时兜底**；任何失败都要给一句人设兜底话术，不能抛 500 或沉默。
- **可配置项落 JSON 文件**（`server/settings.json` 等），同时暴露 `GET/POST` 接口给网站/未来手机 APP；Key 只放 `server/.env`（多模型档案的本机 `server/models.json`/`server/users/<用户>/models.json` 存明文 Key，禁止入库/截图/外发）；`firmware_mp/config.py` 含热点密码与设备令牌，不入库不外传；前端只显示掩码。
- **验证以实测为准：** 自己跑通接口/单测后才说“接口通了”；板子喇叭实际播放和屏幕效果由用户确认，不要替用户宣布“已验证”。

## 项目地图（仓库根目录）

| 路径 | 作用 |
|---|---|
| `server/brain.py` | 单用户大脑 HTTP `:8000`；ASR → `process_text` 路由 → 人设 LLM → TTS；`/cmd` 给板子轮询 outbox；网站静态文件；后台 `auto_chat_loop`/`reminder_loop` |
| `server/ledger.py` / `ledger.json` | 语音记账解析、分类、吐槽台词、存储（A1 范例） |
| `server/weather.py` | Open-Meteo 天气查询、地理编码、内存缓存、WMO 中文映射（A2 范例） |
| `server/portal.py` + `accounts.py` | 多用户测试站（占 `:8000`，与 `brain.py` 互斥）：注册/登录 Cookie、SQLite `accounts.db`、owner、每用户 `users/<名>/` 与独立 worker `127.0.0.1:8100+`、`/u/<名>/...` 反代、设备令牌 `?token=`；无 HTTPS/公网限流，仅本机/局域网测试 |
| `server/model_profiles.py` | 多供应商模型档案（千问/DeepSeek/Kimi/智谱/自定义）、默认档案、连接测试、Key 只回尾号掩码 |
| `server/netutil.py` | 枚举每块非回环 IPv4 网卡做定向子网广播 `BRAIN:<ip>`；`local_ip()` 热点无默认路由回退 `ip addr`/`ifconfig` |
| `server/settings.py` / `settings.json` | 持久化运行设置（`city`、`voice`、`music_dir`、`auto_chat` 默认开、`auto_chat_minutes` 默认 20/范围 1–180）；`GET/POST /settings` |
| `server/games.py` | 小游戏/哄睡离线规则（E3 猜拳/猜数字/故事/笑话，单会话 + `reset()`） |
| `server/song_specials.py` | 特殊歌曲触发器表 `SPECIALS` + `normalize()/match()`（E1 原神启动/救世主/去月球/自由，纯数据不 import brain） |
| `server/reminders.py` / `anniversary.py` | 提醒调度（once/daily/interval/pomodoro/annual；公历默认、农历用 `lunardate`，年度与记忆日期 `mem_*` 同步；气泡标签 `water/med/birthday/anniversary/schedule`） |
| `server/reminders.py` / `reminders.json` | 主动关怀/定时提醒持久化与到点调度（A3/A4） |
| `server/memory.py` / `memory.db` | 长期记忆 SQLite：偏好/日期/作息/其他，语音增删查、聊天自动记、prompt 检索（D1 范例） |
| `server/web/` | 单用户网站 6 页签（线上聊天/控制聊天/状态/账本/设置/调试，`app.js` 无构建；多用户经 portal `/u/<名>/` 访问） |
| `firmware_mp/main.py` | 板端：VAD 录音、`/voice` 上传、动作执行（开机/关灯/放歌/停止/音量/睡眠/唤醒）、`/cmd` 轮询、60 秒 WDT 与断网/失联自动软复位 |
| `firmware_mp/netcfg.py` | 多 WiFi `/wifi.json`（≤6 组）择优连接 + SoftAP 配网（随机 12 位 WPA2 密码 + 6 位 PIN、5 次错锁 30 秒、Cookie 会话、fail-closed） |
| `firmware_mp/screen.py` + `font16.py` | ST7789 240×240 状态 UI（含 `show_setup` 配网信息屏）与 16×16 中文字库 |
| `firmware_mp/config.example.py` | 脱敏配置模板（真实 `config.py` 不入库，含热点密码/TOKEN） |
| `tools/push_file.py` / `serial_capture.py` | 推文件到板子 / 抓串口日志（COM 口 VID 303A:4001） |
| `tools/preview_screen.py` | 主机端渲染屏幕状态 PNG 到 `tools/preview/`（含 `setup_hardening.png`） |
| `tools/.venv/Scripts/python.exe` | 大脑运行用的虚拟环境 |
| `docs/使用说明与教程.md`、`docs/后续功能备选.md`、`docs/更新说明.md` | 用户手册、功能清单、2026-12-27 更新说明 |

## 实施步骤

### 1. 先定意图、动作和路由位置

1. 列出用户可能说的话（含 ASR 常见错字/简写）和期望输出：`kind`、可选 `action`、`reply`、`audios`、结构化字段。
2. 决定是否需要板子新动作。复用已有动作最省事：`none` / `ignore` / `lamp_on` / `lamp_off` / `play_song` / `stop_song` / `vol_up` / `vol_down` / `vol_set`（带 `vol` 0–100）/ `sleep` / `wake`。新增控制类结果推送必须带 `"ok": 1`，否则固件丢弃。新动作必须同时改 `firmware_mp/main.py` 并 `tools/push_file.py` 推板。
3. 在 `brain.py` 的 `process_text` 里选路由槽位。现有顺序（保持硬指令在前）：
   `空文本 → 睡眠/唤醒 → 睡觉 → 停止 → 音量 → 切歌 → 灯 → 小游戏 games.parse_trigger/handle_input → 提醒 parse_voice → 特殊歌曲 song_specials.match → 点歌 parse_song → 记账 → 日期/报时 clock_qa → 地区查询 travel.parse_region_query → 旅游推荐 travel.parse_travel → 城市切换 → 天气 → 长期记忆 memory.parse_voice → 联网搜索 websearch.parse_query → LLM 聊天`（`/text` 时 `games.handle_input` 在更后面也能吃掉猜拳/猜数字回复）。
   注意：地区查询（「我在哪个地区/我在哪」）必须排在城市切换之前，否则软式「我在XX」会把「哪」当城市名；改地区沿用城市切换（`_clean_city` 会剥掉「地区/这边/那边/一带/附近」后缀）；D3 的提醒解析（每天/每隔/明天…/每年生日）都在 `reminders.parse_voice` 一处完成，年度默认公历、显式「农历」才 `lunar=True`；E1 的特殊歌曲必须排在 `parse_song` 之前且触发词要具体（不要写裸「去月球/救世主」）。
   新功能插在「点歌」之后、「LLM」之前；需要抢在别的意图前就在注释里写清原因。
4. 防误抢：给新意图写 `_<feature>_mode(text)` 白名单/黑名单。例如记账的 `LEDGER_BLOCK_WORDS` 显式排除了 `天气/温度/多少度/几`，避免「明天天气22度」「现在多少度」被当成记账；天气的 `_weather_mode` 排除「冷不冷」「你冷…」这类聊天。

### 2. 写独立模块 `server/<feature>.py`

- 只依赖标准库 + `requests`（venv 里已有）；不 import `brain`，避免循环依赖。纯离线规则/内容模块（如 `server/clock_qa.py` 日期报时、`server/travel.py` 地区/旅游推荐）可常驻 `now`/`rng` 参数便于单测（`tools/test_clock_travel.py` 是可参考范例）。
- 数据文件用 `Path(__file__).resolve().parent / "<name>.json"`；读失败返回默认值/空列表，永不崩。
- 写文件线程安全：模块级 `threading.Lock()`；原子替换 `tmp.replace(DATA)`，**Windows 上必须兜底**（杀毒/索引占用会 `PermissionError WinError 5`）：

```python
def _save(entries):
    data = json.dumps({"entries": entries}, ensure_ascii=False, indent=1)
    tmp = DATA.with_name(DATA.name + ".tmp")
    try:
        tmp.write_text(data, encoding="utf-8")
        tmp.replace(DATA)
    except OSError:
        DATA.write_text(data, encoding="utf-8")
        try:
            tmp.unlink()
        except OSError:
            pass
```

- 台词/模板放模块常量里（如 `LEDGER_LINES`、`QUERY_LINES`、`WEATHER_FAIL_LINES`），用 `{item}` / `{amount}` 占位 + `fill()` 填充；语气保持千问大小姐傲娇人设，口播短句（一句 ≤ ~35 个汉字，TTS 更快也不易被截断）。
- 解析函数返回结构化 dict（`{"ok": True/False, ...}`），便于单测和给前端复用。

### 3. 接入 `brain.py`

1. 顶部 `import <feature>`、`import settings`（如需要）。
2. 常量区：触发词/块词/正则；辅助函数命名统一 `_<feature>_...`。
3. 结果构建函数（如 `_weather_result(result, text, timing)`）：
   - 设置 `result["kind"] = "<feature>"`（网页/调试用）；
   - 写结构化字段（如 `result["weather"]`、`result["ledger"]`、`result["city"]`）；
   - 回复一律经 `add_tts(result, reply)`（自动 TTS + 缓存），多句聊天才用 `add_tts_chat`；
   - 网络类调用计时写入 `timing["<feature>"] = _ms(t)`（日志 `[perf]` 可见）。
4. 在 `process_text` 目标槽位插入路由并 `return`。查询/设置类返回 `action: "none"`（板子照常播 `audios`）；网页路径 `web=True` 会自动进 outbox 让板子念。
5. 状态查询/修改端点：`do_GET` 加 `GET /<feature>/...`，`do_POST` 加 JSON 校验分支；需要给板子的信息顺手加进 `/status` 返回（如 `"city": settings.get_city()`）；要显示在屏幕角上的小数据（数字/短英文类别）可加进 `/cmd` 的 `widgets`（`server/widgets.py`），别让 `/cmd` 轮询阻塞在网络调用上（用后台线程刷新缓存）。
6. 若新词会被 ASR 听错：更新 `ASR_PROMPT`（加「常用XX：示例词」）**并同步**在 `transcribe_local` 的 junk 列表里加上相同片段和子串，否则本地 whisper 回退时会把提示词回显当用户内容。

### 4. 持久化与「网站可改」设置

- 新增可配置项放 `server/settings.py`：`DEFAULTS` 字典 + `get_all()/get_city()/set_city()`；新字段加到 `DEFAULTS` 即自动参与 `GET /settings`。
- 提供 `GET /settings` 和 `POST /settings`（JSON `{"city": "保定"}`，也兼容纯文本 body；同时可接受 `/city` 别名）：保存前用 `weather.geocode(city)` 校验存在，失败返回 `400 {"ok":0,"err":"没找到这个城市"}`；成功返回 `{"ok":1,"city":...,"resolved":...,"settings":{...}}`。
- 语音改设置：用正则枚举整个近义动词族（改/换/切/调/定位/搬 × 成/到/为/回/切换回/换回/改回…），取最后一个切换动词之后的文本当值；文本含「城市/地址/位置/定位」等上下文词才算显式（校验失败回复用户“查不到”），否则算软式，必须联网验证成功才生效，失败静默落回普通聊天；再加「我在/我现在在/我回/回到…」前缀软式 + `CITY_SOFT_STOP` 停用词表（吃饭/看书/上班/家…）。别只枚举一两种说法——用户会说「把城市切回唐山」「改回保定」。
- 网站 UI 还没接时，在文档里写明接口；等 F1 独立网站直接在页面加输入框调 `POST /settings`，`/status` 读当前值，前端不带 Key。

### 5. 外部 API（免 Key 类）

- 天气已选 **Open-Meteo**：`https://geocoding-api.open-meteo.com/v1/search` + `https://api.open-meteo.com/v1/forecast`（`daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max`、`current=temperature_2m,apparent_temperature,weather_code`、`timezone=Asia/Shanghai`、`forecast_days=4`）。实测 `requests` 直连可用，无需代理。
- **地理编码坑：** 裸「唐山」「保定」会匹配到四川/云南同名小村庄；查询名自动补「市」后缀（`key + "市"`）后得到正确的唐山市/保定市。结果按 `(是否行政中心 feature_code PPLA/PPLC/ADM, 名称是否精确匹配, population)` 取最大。查不到也缓存 `None`（负缓存），避免每次聊天都等 0.5s 网络。
- 缓存：模块内 `_cache` + `threading.Lock()`，地理 7 天、预报 30 分钟；`timeout` 6–8 秒；失败返回 `None`，由 `brain.py` 用兜底话术回应。
- 备选已验证可用：`https://wttr.in/<urlencode(city)>?format=j1&lang=zh`（约 0.7s）；Nominatim 在本机超时不可用。

### 6. 口播与字段约定

- 天气：`_weather_day`（大后天=3 / 后天=2 / 明天=1 / 今天·现在=0；无日期词时「带伞/雨伞」默认明天，其余今天）、`_weather_city_from_text`（去掉前缀词与日期/天气词后剩 2–8 个汉字视为城市，失败回退设置城市）、`_fmt_temp`（负数说「零下N度」）、`_weather_reply(w, day, want_umbrella)`：
  - 雨/雪 → 必须带伞；无雨且问的是天气/伞 → 「伞就不用带了」；只问冷不冷/多少度 → 省略带伞句。
  - 有雨雪、无雨、网络失败三类话术都要实测。
- 记账：`kind="ledger"`，`result["ledger"]` 带 `entry`/`today_total` 或 `query` 汇总；`GET /ledger/summary` 供网页/前端展示。

#### 6.1 2026-12-27 新增能力与接口边界

- **音量 0–100**：`POST /volume`（JSON `{"vol": 0~100}`）取整到 5 的倍数下发 `action:"vol_set"` 并带 `vol`；板子 `/vol.txt` 存 `v2:NN`，`/cmd?vol=` 保护同步；TTS/歌曲增益为平方曲线（`tts_gain_q10=vol*vol`，`song_gain_q10=vol*vol//2`）；回归 `tools/test_volume.py`。
- **自主聊天**：`settings.json` 的 `auto_chat`（`enabled` 默认 true，`minutes` 默认 20，范围 1–180）；`POST /settings {"auto_chat":{"enabled":...,"minutes":...}}`；`/status` 或 `/settings` 返回当前配置；后台只在板子在线/醒着/空闲/未放歌/outbox 空时推 `kind:"auto_chat"`，只追加助手消息到 `/history`，用户活动重置空闲计时，睡觉/离线不堆积。
- **多用户门户**：`portal.py` 与单用户 `brain.py` 都监听 `:8000`，测试时按需启动其一；登录会话 Cookie `qqsid`、注册 `/register`、账号 `/account`、反代 `/u/<用户名>/...`、设备令牌 `?token=`（无 token 回退 owner）；用户数据位于 `server/users/<用户名>/`，别直接改/删真实用户数据；测试站无 HTTPS/公网限流，只能本机/局域网测试。
- **网络层**：大脑 UDP 发现必须用 `server/netutil.broadcast_targets()` 逐网卡子网广播；板端配网逻辑在 `firmware_mp/netcfg.py`，改配网页/安全时必须过 `tools/test_netcfg.py`（WPA2/fail-closed/PIN 门禁/锁定/Cookie 会话轮换/不泄露密钥）。
- **双端协议**：门户 `_handle_user_extra` 处理 `profiles`、`profiles/save|test|delete|default`、`voice/key`；模型 Key 在 `/settings` 只回尾号掩码，绝不回明文；`server/models.json`/`server/users/*/models.json`/`server/.env`/`firmware_mp/config.py`/`accounts.db`/`users/` 已加入根 `.gitignore`，文档/日志/截图不得出现真实 Key、热点密码或令牌。

## 7. 测试与重启大脑

1. **模块级单测**（先在宿主上把解析/话术跑顺，import brain 安全，服务在 `if __name__ == "__main__": main()`）：

```bash
cd <仓库根目录>
PYTHONIOENCODING=utf-8 tools/.venv/Scripts/python.exe -X utf8 -c "
import sys; sys.path.insert(0, 'server')
import brain, weather
print(brain._weather_city_from_text('后天保定天气'))
print(brain._ledger_mode('明天天气22度'))
"
```

2. **重启大脑**（Windows git-bash）：

```bash
PID=$(netstat -ano | grep ":8000 " | grep LISTENING | awk '{print $5}' | head -1)
[ -n "$PID" ] && taskkill //PID $PID //F
cd <仓库根目录>
PYTHONIOENCODING=utf-8 tools/.venv/Scripts/python.exe -u -X utf8 server/brain.py > server/brain.log 2>&1 &
```

用后台任务启动，不要同时起两份；确认 8000 只有一个监听进程。若当前跑的是 `portal.py`（多用户测试站），它同样占 `:8000`，需先停掉对应进程或改测 `portal.py` 下的用户路由 `/u/<用户名>/...`，二者互斥。

3. **端到端 HTTP 测试**（中文一律用 Python urllib 发 UTF-8，git-bash 里 curl 发中文会乱码）：

```python
import json, time, urllib.request
BASE = 'http://127.0.0.1:8000'
def req(method, path, data=None):
    hdr = {'Content-Type': 'application/json'} if data is not None else {}
    if data is not None and not isinstance(data, (bytes, bytearray)):
        data = data.encode('utf-8')
    r = urllib.request.Request(BASE + path, data=data, headers=hdr, method=method)
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            return resp.status, json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode('utf-8'))
```

测试序列要点：
- 先 `GET /status` 等就绪，看 `online` / `sleeping` / `city`；再 `GET /hello` 清空 outbox 且把大脑 `_sleeping=False`（否则 `/text`、`/web/send` 会被当睡眠态 `ignored`）。
- `POST /text` body `{"text": "..."}`：只测大脑，不推板子、不进历史污染 outbox。
- `POST /web/send` body 纯文本：走网页链路，在线板子会收到并念出来（返回 `delivered:true`）；验证「网页改设置 / 推播报」时用它。
- 覆盖：正常查询、指定城市、换城市后复查、恢复默认、非法输入 400、边界句（「我在吃饭」「冷不冷」不误触）、数据落盘（`settings.json` / `ledger.json`）。
- 测试结束：清掉测试产生的数据（如测试记账条目），设置恢复到用户默认（当前唐山），`GET /hello` 清 outbox，确认 `/status` 的 `online` 恢复、城市正确。
- 板子测试：`tools/serial_capture.py --seconds 60 --reboot --out log.txt` 看 `[perf]` / `[done]`；真实语音交互与听感必须请用户确认。

### 8. 收尾与交接

- 更新 `docs/后续功能备选.md`（把对应项改 `[x]` 写清完成内容/未做项/建议下一步）、`docs/更新说明.md` 和 `docs/使用说明与教程.md`（「能说的话」加用法、接口说明给网站/未来 APP）。
- 更新 `esp32-voice-companion/SKILL.md` 里受影响的协议/路由/端点列表与测试项；运行项测试别改用户真实数据，扫描确认文档/日志不含 API Key、热点密码或 token。
- 交付时说明：改了什么文件、怎么用（语音示例 + HTTP 接口）、测了什么、哪些需要用户亲耳/亲眼确认（板子播放、屏幕）；多用户门户只是测试站，不要声称可直接公网部署。

## 常见坑速查

| 现象 | 原因 / 处理 |
|---|---|
| `/control`、`/text` 返回 `kind=ignored` | 大脑处于睡眠态（上次板子报过 `sleep=1`）：先发「醒醒」或 `GET /hello` |
| `/hello` 后 `/status` 的 `ip` 变成 `127.0.0.1` | `/hello` 用请求来源当板子 IP；等 600ms 板子 `/cmd` 轮询自动纠正，别慌 |
| 保存 JSON 报 `PermissionError WinError 5` | `os.replace` 在 Windows 被占用；用上面的原地覆写兜底 |
| 中文参数/body 乱码 | git-bash curl 按 GBK 发；改用 Python urllib 显式 UTF-8 |
| Open-Meteo 返回外省小村庄 | 城市名没补「市」；用 `key + "市"` 且按 feature_code/population 排序 |
| 普通聊天被新意图拦截 | 加块词/停止词；软触发必须在线校验通过才生效，失败静默回落 LLM |
| 本地 whisper 把提示词当内容 | `ASR_PROMPT` 每次改动都同步更新 `transcribe_local` 的 junk 列表；junk 仅在输出含 `_ASR_ECHO_MARKS` 回显标记时才删（防止误删用户真说出的提示词例句） |
| 想测本地 ASR 兜底 | `ASR_MODE=cloud` 默认 800ms hedge（`ASR_HEDGE_MS`），`tools/test_asr_fast.py` 覆盖策略单测 + 真实 GPU；CUDA 需 venv 装 `nvidia-cublas-cu12 nvidia-cudnn-cu12` 并由 `_asr_add_cuda_dlls()` 暴露 DLL |
| 板子播报尾音被切 / 长歌中断 | 板端 `tx_drain()` + 200ms 尾静音已有；网页推长回复注意别超时，保持短句 |
| 多句回复只播第一句/漏句或续播延迟很大 | `followup` 仅用于语音且未放歌暂停/非睡眠路径；放歌暂停中会续歌、网页「听语音」只放 `audios` 里的内容，所以这些路径必须返回合并后的单 WAV |
| 新 `kind` 网页/前端不认识 | 现有网页按 `action/reply/audios/online/delivered` 工作；新字段向后兼容即可，改 `app.js` 后跑 `tools/web_ui_test.mjs` |
| 年度日期被理解成农历 / 农历换算不准 | 产品约定：裸「2月12号」默认**公历每年**，只有文本含「农历/阴历」才 `lunar=True`；农历换算用 `lunardate`（小月三十兜底廿九，公历 2/29 平年按 2/28）；改 `occasion` 时记得联动默认 `screen/title/message/pool`（见 `reminders.update_task`） |
| 同步任务被误删或测试后残留 | 同步任务 id `mem_<记忆id>` + `source_memory_id`，`delete_custom()` 和 `/reminders/delete` 都要保护；测试清理用内置+同步任务为基线，不要动 `server/memory.db` 里的真实记忆（id 34 生日） |
| `:8000` 被占 / 测试站与单用户大脑冲突 | `portal.py` 与 `brain.py` 互斥；先查正在监听 `:8000` 的进程并停对应服务，不要同时起两份；改 `server/` 后要重启 |
| 自主聊天打扰/睡觉乱说话 | 只在板子在线、醒着、空闲、未放歌、outbox 空时推；历史只追加 assistant 消息；网页 `/hello` 不重置空闲计时 |
| `server/models.json` 或日志疑似泄露 Key | 模型档案本机存明文 Key 用于调用；前端只回尾号掩码；禁止截图/提交/外发，`.env`/`models.json`/`users/`/`accounts.db` 已被 `.gitignore` 排除，日志与文档里出现 Key 要立刻脱敏 |
| 配网 AP/WiFi 测试误真机 | 固件改动先跑 `tools/test_netcfg.py`（CPython 桩），推板前必须获用户同意；配网屏幕真机观感、自主聊天/音量听感需用户确认 |

## 验收清单（新语音功能通用）

- [ ] 规则单测：典型句 / 变体句 / 干扰句（不误抢 LLM、不误抢其他意图）全过
- [ ] `/text` 返回正确 `kind`、`reply`、`audios` 非空，`/audio/<wav>` 可下载
- [ ] `/web/send` 板子在线时 `delivered:true`，板子实际播报
- [ ] 持久化设置重启大脑后保留；`GET/POST /settings` 正常与 400 校验都通过
- [ ] 外部 API 断网/超时走兜底话术；缓存生效（第二次查询明显更快）
- [ ] ASR_PROMPT 与 junk 列表已同步；文档、功能清单、skill、memory 已更新
- [ ] 测试数据已清理、默认城市恢复、outbox 已清空
- [ ] 明确告知用户哪些效果需要其本人实听/实看确认

## 参考

- 记账 + 天气完整实录（函数清单、常量、接口、测试输出）：[references/weather-ledger-walkthrough.md](references/weather-ledger-walkthrough.md)
- 定时提醒 / 主动关怀范例（A3/A4）：`server/reminders.py` + `brain.py` 的 `reminder_loop` 后台线程与 `_reminder_voice_result`、`/reminders/add|update|delete|dismiss|fire|push`、网页设置页 `#rem-care` 与 `tools/web_ui_test_a3a4.mjs`；演示了「独立模块持久化任务 + 定时到点推 outbox + 结果带 `screen` 让板子切表情」的写法
- 长期记忆范例（D1）：`server/memory.py`（stdlib `sqlite3`，模块级 `RLock` + 每次 `_run` 建连/建表，唯一约束 `norm` 去重）+ `brain.py` 的 `_memory_voice_result` / `qwen_reply` 注入 `memory.context()` / 聊天后 `memory.auto_extract()`、`/memory/*` 端点、网页 `#mem-block` 与 `tools/test_memory.py`、`tools/test_memory_api.py`、`tools/web_ui_test_d1.mjs`；演示了「独立规则解析 + 数据库持久化 + prompt 检索注入 + 网页管理区」的写法，以及陷阱：记账 `_ledger_mode` 的宽松触发会抢走「记一下我每天…」，需在记账分支里让给 `memory.parse_voice`
- 搭建与硬件协议主 skill：`skills/esp32-voice-companion/SKILL.md`
- 2026-12-27 封盘记录：`docs/更新说明.md`、`README.md`；门户/账号实现见 `server/portal.py`、`server/accounts.py`、`server/model_profiles.py`，测试 `tools/test_portal.py`、`tools/test_volume.py`、`tools/test_phone_only.py`、`tools/test_netcfg.py`
