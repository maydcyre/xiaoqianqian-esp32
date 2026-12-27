# 小千千 · ESP32 语音桌宠大小姐

用 **ESP32-S3 + MicroPython** 做身体，**PC Python 大脑**做脑子，**通义千问**做嘴和脑子，手搓一个能看、能听、能唱、能聊、能玩、会撒娇的桌面 AI 语音陪伴机器人。

> 当前版本：2026-12-27 小封盘。详细更新见 [docs/更新说明.md](docs/更新说明.md)，完整功能进度见 [docs/后续功能备选.md](docs/后续功能备选.md)。

- 板子只负责听、播、灯、屏和状态机；所有智能（ASR → 意图路由 → 人设 LLM → TTS / 歌曲）都在电脑上的 `server/brain.py`（或 `server/portal.py` 多用户测试站）
- 1.54 寸彩屏像素头像 + 表情 + 小组件 HUD（时钟 / 今日记账 / 天气 / 好感度）
- 边说边上传的流式 ASR，硬指令 0.5~1 秒开口
- 多 WiFi 自动择优 + SoftAP 安全配网 + 定向 UDP 发现 + 60 秒硬件看门狗
- 网页控制台六页签：线上聊天 / 控制聊天 / 状态 / 账本 / 设置 / 调试（不启动大脑也能用浏览器直连阿里云）
- 可选多用户测试站：注册登录、每人独立数据与大脑进程、模型档案、设备令牌

| 待机 | 原神启动 | 放歌 | 睡觉 |
|---|---|---|---|
| ![idle](tools/preview/idle.png) | ![genshin](tools/preview/genshin.png) | ![song](tools/preview/song.png) | ![sleep](tools/preview/sleep.png) |

| 配网信息屏 | 提醒气泡 |
|---|---|
| ![setup](tools/preview/setup_hardening.png) | ![water](tools/preview/water_open.png) |

> 更多界面预览（5 种待机小表情、提醒气泡、小组件）在 `tools/preview/`。

---

## 功能特性

**语音交互**
- 开灯/关灯、音量 0–100（语音「大声点/小声点」±10，板载音量键 ±5）、放歌 / 切歌 / 停歌、睡觉 / 唤醒（支持按板子 BOOT 键物理唤醒）
- 天气 / 带伞（Open-Meteo 免 Key，城市可语音切换）
- 语音记账 + 今日/本月统计、日期报时、月历
- 主动关怀与定时提醒（一次性 / 每天 / 间隔 / 番茄钟 / 每年生日纪念日，公历默认、农历可选）
- 长期记忆（SQLite，语音增删查 + 聊天自动记 + 人设 prompt 注入）
- 联网搜索 / 股票指数 / 实时金价汇率（免 Key，模板直答 + 搜索总结）
- 小游戏 / 哄睡：猜拳三局两胜、猜数字、睡前故事、冷笑话
- 地区查询 + 离线景点旅游推荐
- 高德地图路径规划：驾车 / 公交 / 步行口播距离、耗时、主要道路与换乘（需在 `server/.env` 配置 `AMAP_KEY`，未配置走兜底话术）
- 点歌：默认歌单 + 自定义音乐文件夹（多目录递归扫描、模糊找歌）
- 四首特殊歌（专属台词）：**原神启动**（整屏 logo + 循环播放直到打断）、我是救世主、我想去月球、可以自由一点吗
- 放歌中语音控制 / 直接打断聊天 / 网页打字打断，音乐几乎不断音
- **自主聊天**：安静一段时间后（默认 20 分钟，可网页设置开关与间隔）主动找话题，仅在板子在线、醒着、空闲且未放歌时触发

**音频与识别**
- 板端 VAD 录音（高通滤波 + 动态基线 + 自适应收尾），流式 chunked 上传 `POST /voice/stream`
- 大脑发现句尾静音 125ms 提前识别；云端 `qwen3-asr-flash` 与本地 GPU `faster-whisper` 并发竞速（hedge）
- 睡眠唤醒词专门竞速（云端只回「嗯」也能被本地救回）
- TTS `qwen3-tts-flash`（7 种音色），ffmpeg 转 16k 单声道并在尾部补 400ms 静音防止尾字被切；按文本 md5 缓存；手机无 ffmpeg 时可用纯 Python 重采样兜底

**联网与配网**
- **多 WiFi 自动选择**：板子 `/wifi.json` 保存最多 6 组 WiFi，开机扫描按信号择优连接，失败自动换下一个
- **SoftAP 安全配网**：全部已保存 WiFi 都连不上时自动开启 `XiaoQianQian-Setup`（`192.168.4.1`）；每次配网会话随机生成 12 位 WPA2 热点密码 + 6 位 PIN，显示在板子屏幕；强制 WPA2、配置失败直接停 AP（fail-closed）；PIN 连续错 5 次锁 30 秒，未登录不泄露已保存 SSID
- **定向 UDP 发现**：`server/netutil.py` 按每块网卡子网定向广播 `BRAIN:<ip>`，多网卡/手机热点也能发现；`local_ip()` 在无默认路由时回退 `ip addr`
- **看门狗与自动恢复**：60 秒硬件 WDT；WiFi 断线 ≥180 秒或大脑失联 ≥300 秒自动软复位

**屏幕 UI**
- 240×240 RGB565 全屏帧缓冲，像素头像纯代码绘制（椭圆/线段/点），中文 16×16 点阵字库
- 状态：连接中 / 待机（眨眼、随机小表情、背光自动变暗）/ 在听 / 思考中 / 说话中（口型）/ 放歌（歌名+进度条）/ 原神启动（整屏 logo）/ 睡觉 / 送礼奶茶 / 不许加班 / 5 种提醒气泡 / 记完账「记好啦」小本子气泡 / 配网信息屏（AP、随机 PASS、放大 PIN、URL）
- 小组件：时钟、今日记账金币、天气图标、好感度爱心条（只局部刷新不闪屏）
- 好感度系统：夸/凶/记账/天气影响分值，三档表情与语气联动

**网页控制台**（`http://电脑IP:8000/`）
- 线上聊天（可切浏览器直连阿里云，Key 只存 localStorage）/ 控制聊天 / 状态 / 账本 / 设置（城市、音色、音乐文件夹、提醒日历、长期记忆、自主聊天、人设）/ 调试（11 组 65 条一键触发指令，可切「推给板子 / 只测大脑」看原始 JSON）

**多用户测试站**（`server/portal.py`，与单用户大脑都占 `:8000`，二选一）
- 注册/登录 Cookie 会话；第一个注册账号自动成为 owner，可继承原有单用户数据与旧 Key
- 每个账号独立数据目录 `server/users/<用户名>/` 和独立 `brain.py` worker（`127.0.0.1:8100+`），互不影响；`/u/<用户名>/...` 反向代理网页控制台与所有 API
- 模型档案 `server/model_profiles.py`：支持千问 / DeepSeek / Kimi / 智谱 / 自定义，多档案一默认、连接测试、Key 只回显尾号掩码
- 设备令牌：在 `/account` 生成/撤销，填入板子 `config.py` 的 `TOKEN` 后板端请求自动带 `?token=`
- **仅作本机/局域网测试站**：无 HTTPS、无公网限流，不要直接暴露到公网

---

## 仓库结构

```
firmware_mp/         板端 MicroPython 固件
  main.py            VAD 录音、流式上传、播放/歌曲流、动作执行、/cmd 轮询、按键、WDT
  netcfg.py          多 WiFi 记忆 + SoftAP 配网门户（随机 WPA2 密码 + PIN 门禁）
  screen.py          彩屏 UI（状态、头像、小组件、气泡、背光、配网屏）
  font16.py          16×16 中文字库（tools/gen_font16.ps1 生成）
  genshin_img.py     原神 logo RLE 点图（tools/gen_screen_image.py 生成）
  config.py          WiFi / 大脑地址配置（仓库内为占位值，⚠ 改成你自己的，不要提交真实密码）
  config.example.py  配置模板（字段说明）
server/              PC 大脑
  brain.py           HTTP :8000；ASR → 路由 → LLM → TTS；/voice/stream、/audio、/cmd、/status、/volume…
  portal.py          多用户测试站 HTTP :8000（注册登录、/u/<用户名>/ 代理、设备令牌）
  accounts.py        账号/会话/SQLite 账号库/设备令牌
  model_profiles.py  多模型档案与 API Key（保存在本机，前端只显示尾号）
  netutil.py         多网卡定向 UDP 广播与本机 IP 识别
  ledger.py  weather.py  settings.py  memory.py  reminders.py  anniversary.py
  clock_qa.py  travel.py  nav.py  games.py  websearch.py  song_specials.py  mood.py  widgets.py
  persona.txt        默认人设提示词（可改）
  web/               网页控制台（无构建，原生 JS）
  .env.example       → 复制为 .env 填 DASHSCOPE_API_KEY（可选 AMAP_KEY）
  requirements.txt   服务端与工具依赖
docs/                使用说明与教程 / 更新说明 / 从零搭建完整清单 / 视频脚本 / 后续功能备选 / 硬件进阶方案
skills/              AI Agent Skills（搭建/新增功能/声线克隆，可直接安装或给 Agent 读）
tools/               推固件、串口抓日志、生成字库/点图、屏幕预览、单元测试与 UI 测试
vibe_images/         生成整屏点图用的源 PNG
qwDXJ/mp3/           放你自己的音乐文件（不入库）
```

---

## 硬件

| 模块 | 引脚 / 说明 |
|---|---|
| ESP32-S3 N16R8（小智 AI 套件扩展板） | MicroPython v1.29.0（Octal-SPIRAM 版本） |
| 麦克风 INMP441（I2S0 RX） | WS=4 / SCK=5 / SD=6，只取左声道 |
| 功放 MAX98357A（I2S1 TX） | BCLK=15 / LRC=16 / DIN=7，**VIN 接 3.3V** |
| WS2812 灯 | GPIO 48 |
| 1.54 寸 ST7789 240×240 彩屏（8 针无触摸） | SCL=21 / SDA=47 / RES=45 / DC=40 / CS=41 / BLK=42，SPI(1) 40MHz，直插扩展板 TFT 座 |
| 板载音量键（GT-44P 扩展板） | 音量+ IO38 / 音量- IO39（按下为低电平，可在 `config.py` 改） |
| 喇叭 | 接功放绿端子；USB / 充电宝供电 |

> ⚠ 功放 VIN 一定要接 3.3V；如果放歌/连 WiFi 瞬间板子重启，把 `config.py` 的 `WIFI_TXPOWER` 保持为 8（默认值），并换短粗 USB 线。

---

## 快速开始

### 1. 准备
> 下面命令以 Windows 为例。macOS / Linux 把 `tools\.venv\Scripts\python.exe` 换成 `tools/.venv/bin/python`，启动大脑用 `python server/brain.py`（`server/启动大脑.bat`、`server/启动多用户网站.bat` 仅 Windows）；ffmpeg 用系统包管理器安装并确保在 PATH 中（macOS `brew install ffmpeg`，Linux `sudo apt install ffmpeg`）；串口用 `SER_PORT` 指定（如 `/dev/ttyACM0` 或 `/dev/cu.usbmodem...`）。

- Python 3.11+、ffmpeg（加入 PATH）、[esptool](https://pypi.org/project/esptool/)、MicroPython v1.29.0 ESP32-S3 Octal-SPIRAM 固件
- 一个通义千问（阿里云百炼）API Key：https://bailian.console.aliyun.com/ → API-KEY 管理（多用户测试站可每个账号在网页里填自己的 Key）
- 手机 2.4GHz 热点（板子和电脑连同一个）

```powershell
# 在项目根目录建虚拟环境并装依赖
python -m venv tools\.venv
tools\.venv\Scripts\python.exe -m pip install -U pip
tools\.venv\Scripts\python.exe -m pip install -r server\requirements.txt
# 可选：有 N 卡想让本地 ASR 跑 GPU
tools\.venv\Scripts\python.exe -m pip install nvidia-cublas-cu12 nvidia-cudnn-cu12
```
> 没有 N 卡也能跑：本地 whisper 会自动回落 CPU（较慢，仅作兜底；主要走云端 ASR）。

### 2. 刷板子
1. 用 esptool 烧录 MicroPython 固件到 ESP32-S3。
2. 改 `firmware_mp/config.py`：填你的 `SSID`、`PASS`（`HOST` 只是发现失败时的兜底，正常会通过 UDP 广播自动发现电脑 IP）；`config.py` 在仓库里是占位值，`config.example.py` 是字段说明模板。真实热点密码与设备 `TOKEN` 不要提交到 git。
3. 推固件文件（`push_file.py` 会自动识别 ESP32 串口，也可设 `SER_PORT` 指定，如 PowerShell `$env:SER_PORT="COM5"`、macOS/Linux `SER_PORT=/dev/ttyACM0`；**先推 `genshin_img.py` 再推 `screen.py`**）：

```powershell
tools\.venv\Scripts\python.exe tools\push_file.py firmware_mp\genshin_img.py
tools\.venv\Scripts\python.exe tools\push_file.py firmware_mp\screen.py
tools\.venv\Scripts\python.exe tools\push_file.py firmware_mp\font16.py
tools\.venv\Scripts\python.exe tools\push_file.py firmware_mp\netcfg.py
tools\.venv\Scripts\python.exe tools\push_file.py firmware_mp\config.py
tools\.venv\Scripts\python.exe tools\push_file.py firmware_mp\main.py
```
推完在串口工具里按 `Ctrl-D` 软重启，看到 `SCREEN ready` → `WIFI OK` → `HOST ... (discovered)` → `READY` → `MIC ready` 即可。

4. **连不上已保存 WiFi 时**：板子自动开启配网热点 `XiaoQianQian-Setup`（无互联网），屏幕显示 `AP / PASS / PIN / URL`：
   - 用手机/电脑连接 `XiaoQianQian-Setup`，输入屏幕上的 `PASS`；
   - 浏览器打开 `http://192.168.4.1/`，输入屏幕上的 6 位 `PIN` 登录（5 次错误锁定 30 秒）；
   - 登录后可扫描并保存新 WiFi，保存成功后板子自动连接并退出配网；失败则保持配网状态可重试。
   - 提示：开热点的手机通常不能同时连板子配网热点，可借第二台设备，或先关热点 → 连配网热点保存 → 再开热点。

### 3. 配置大脑
1. 复制 `server/.env.example` 为 `server/.env`，填入 `DASHSCOPE_API_KEY=sk-你的key`；想用路径规划再填 `AMAP_KEY=你的高德Web服务Key`（可选，不配则导航句走兜底话术）。
2. （可选）编辑 `server/persona.txt` 改人设（仓库内是默认人设，不要写入个人隐私）；把 mp3 放进 `qwDXJ/mp3/`（特殊歌需命名为 `原神启动.mp3`、`我想当救世主.mp3`、`去月球.mp3`、`我想自由.mp3`，或同名的 `.wav/.flac` 等）。
3. 启动服务（二选一，都占用 `:8000`，**互斥运行**）：
   - 单用户直连：双击 `server/启动大脑.bat`（或 `tools\.venv\Scripts\python.exe server\brain.py`），看到 `brain starting ... listen : 0.0.0.0:8000` 和 `[warm] songs + canned tts ready`。
   - 多用户测试站：双击 `server/启动多用户网站.bat`（或 `tools\.venv\Scripts\python.exe server\portal.py`），浏览器打开 `http://本机IP:8000` 注册/登录；每个账号独立数据、独立 API Key、独立大脑进程。**仅本机/局域网测试，不要暴露公网。**
4. 浏览器打开 `http://localhost:8000/` 使用网页控制台；手机连同一热点用 `http://电脑热点IP:8000/`。

### 4. 说说话
- 「开灯」「关灯」
- 「大声点」「小声点」「音量调到 70」
- 「随便放首歌」「我想听《如愿》」
- 「千问千问，原神启动」
- 「明天天气怎么样」「要带伞吗」
- 「奶茶 22」「今天花了多少钱」
- 「每天八点提醒我吃药」「2月12号提醒我生日」
- 「记住我喜欢喝冰美式」「你记得我什么」
- 「贵州茅台股价」「今天有什么新闻」
- 「从家到公司怎么走」「从唐山到北京开车多久」（需配置 `AMAP_KEY`）
- 「来玩猜拳」「猜数字」「讲个睡前故事」
- 「先去睡觉」→「醒醒，醒醒」（或按 BOOT 键）
- 安静一会儿不说话，小千千会按「自主聊天」间隔主动找话题（可在网页设置里开关/调间隔）

---

## 自定义

| 想改什么 | 怎么改 |
|---|---|
| 对你的称呼 | 代码/话术里默认叫「用户」，全局搜索替换「用户」成你的昵称即可（`server/brain.py`、`reminders.py`、`games.py`、`app.js` 等；`persona.txt` 里的人设也可一起改） |
| 人设/语气 | 编辑 `server/persona.txt`，或打开网页「设置 → 人设提示词」保存即时生效 |
| 音色 | 网页「设置」页选择（Cherry / Serena / Ethan / Chelsie / Dylan / Jada / Sunny），或用 `POST /settings {"voice":"Serena"}` |
| 城市 | 网页「设置」或直接说「城市改成保定」 |
| 音乐文件夹 | 网页「设置 → 音乐文件夹」填本机目录（多个用 `;` 隔开，会递归子目录） |
| 特殊歌 | `server/song_specials.py` 的 `SPECIALS` 加一条（`id/triggers/song/reply`，可选 `screen`/`loop`）；新增中文歌名/台词字记得重跑 `tools/gen_font16.ps1` 并推 `font16.py` |
| 自主聊天 | 网页「设置 → 自主聊天」开关与间隔（1–180 分钟，默认 20） |
| 配网热点 | 改 `firmware_mp/config.py` 的 `AP_SSID`/`AP_IP`；WPA2 密码与 PIN 每次配网会话随机生成，只显示在板子屏幕 |
| 多用户测试站 | 启动 `server/portal.py` 后访问 `/register`；账号、设备令牌与模型档案在 `/account` 管理 |
| 新增语音技能 | 参照 [`skills/esp32-voice-feature-dev/SKILL.md`](skills/esp32-voice-feature-dev/SKILL.md) 和 `server/` 里现有模块，独立写一个 `server/<feature>.py`，在 `brain.py` 的 `process_text` 路由里接入 |

---

## Skills（给 AI 编程助手）

仓库自带 3 个可直接安装的 Agent Skill，纯 Markdown，无构建依赖：

- [`skills/esp32-voice-companion`](skills/esp32-voice-companion/SKILL.md)：从零搭建 / 改造整机（接线、固件、彩屏、大脑、协议、排错、踩坑）
- [`skills/esp32-voice-feature-dev`](skills/esp32-voice-feature-dev/SKILL.md)：给大脑新增语音技能的完整流程与防误抢/测试套路
- [`skills/replicate-voice-timbre`](skills/replicate-voice-timbre/SKILL.md)：仿制声线（GPT-SoVITS / CosyVoice2 等）并接入 `brain.py`

安装方法、直接引用的用法和二次开发建议见 [`skills/README.md`](skills/README.md)。也可以 Fork 本仓库后直接改 `skills/` 里的 Markdown，做自己的创新。

---

## 测试

> `tools/asr_samples/*.wav` 是用 Windows SAPI（Huihui）合成的 16k 单声道测试音，不是真人录音；仅用于本地 ASR 回归，可放心保留。

```powershell
# 纯规则/逻辑/隔离式测试（使用临时目录与随机端口，不碰真实数据与 :8000）
tools\.venv\Scripts\python.exe tools\test_netcfg.py       # 配网 WPA2/PIN 安全链路（模拟 network/screen，不联网）
tools\.venv\Scripts\python.exe tools\test_volume.py       # 音量 0-100（临时目录 + 随机端口启动 brain）
tools\.venv\Scripts\python.exe tools\test_portal.py       # 多用户门户/认证/隔离/令牌（临时目录 + 随机端口）
tools\.venv\Scripts\python.exe tools\test_phone_only.py   # 手机无 ffmpeg 场景（临时目录 + 随机端口）

# 其余规则/逻辑单元测试（多数不联网）
tools\.venv\Scripts\python.exe tools\test_clock_travel.py
tools\.venv\Scripts\python.exe tools\test_games.py
tools\.venv\Scripts\python.exe tools\test_songs.py
tools\.venv\Scripts\python.exe tools\test_websearch.py
tools\.venv\Scripts\python.exe tools\test_nav.py
tools\.venv\Scripts\python.exe tools\test_ledger_bubble.py
tools\.venv\Scripts\python.exe tools\_b2_test.py        # 需要大脑已启动，测流式 /voice/stream

# 网页 UI 回归（需要 Node + Playwright；会启动浏览器）
node tools\web_ui_test.mjs
```

其余测试脚本：`test_memory*.py`、`test_reminders*.py`、`test_proactive.py`、`test_brain_control.py`、`test_asr_fast.py`、`web_ui_test_f1.mjs`、`web_ui_test_debug.mjs`、`web_ui_test_a3a4.mjs`、`web_ui_test_d1.mjs`。部分测试需要已配置 `server/.env` 或大脑正在运行（如 `test_memory.py` 的 LLM 注入段、`test_brain_control.py`、`_b2_test.py`）。

---

## 文档

- [更新说明](docs/更新说明.md)：2026-12-27 小封盘更新汇总（多 WiFi/配网、音量 0–100、自主聊天、多用户测试站、WDT）
- [使用说明与教程](docs/使用说明与教程.md)：完整功能说明 + 从零搭建 + 排错 + 亮点
- [从零搭建完整清单](docs/从零搭建完整清单.md)：按步骤打勾的复刻清单
- [后续功能备选](docs/后续功能备选.md)：已完成项详情与可扩展方向
- [哔哩哔哩视频脚本](docs/哔哩哔哩视频脚本.md)：演示视频脚本与录制清单
- [Skills 使用与二次开发](skills/README.md)：把项目经验装进 AI 编程助手，或 Fork 后改造
- [硬件进阶方案](docs/硬件进阶方案.md)：G1 一体板 / G2 舵机 / G3 摄像头 / G4 本地 NPU 或小主机的选型、接线与风险（方案稿，待拍板）

---

## 注意事项

- **只在可信网络使用**：单用户 `brain.py` 监听 `0.0.0.0:8000` 且没有登录鉴权，同一 Wi-Fi 下的任何设备都能打开网页控制台、读写账本与长期记忆、改人设，并通过 `/text` 消耗你的 API 额度。多用户 `portal.py` 目前是**测试级**：无 HTTPS、无公网频率限制，只适合本机/局域网测试。都不要在公共 Wi-Fi 下运行，也不要直接映射到公网。
- **尚未加固的边界**：大脑 UDP 发现与板端 HTTP 无签名/令牌校验（门户可选设备令牌 `?token=`；未带 token 的旧板子会回退到 owner），`/wifi.json` 与 `config.py` 中的 WiFi 密码在物理 USB 访问下可读。
- **API Key 只放本地**：单用户放 `server/.env`；多用户测试站会把各账号 Key 以明文保存在 `server/accounts.db` 与 `server/users/<用户名>/models.json`（调用所需），前端只显示尾号。本项目不含任何真实 Key；请不要把 `.env`、`models.json`、`accounts.db`、`users/` 提交到 git，也不要放进截图/视频。
- **配网安全**：SoftAP 强制 WPA2，WPA2 密码与 PIN 每次配网会话随机生成，只显示在板子屏幕，不打印到串口、不回显到页面；配置失败直接停止 AP，不回退开放热点。
- **音乐版权**：仓库不附带任何音乐文件，`qwDXJ/mp3/` 里的歌曲请自行准备（正版/无版权素材）。
- **个人数据不入库**：`memory.db`、`ledger.json`、`reminders.json`、`mood.json`、`settings.json`、`accounts.db`、`server/users/`、`cache/`、串口日志等运行时文件已加入 `.gitignore`，首次运行会自动生成默认值。`firmware_mp/config.py` 在仓库内是占位值，真实热点名/密码/TOKEN 请勿提交。
- 本项目是个人学习/娱乐作品，与阿里巴巴通义千问官方无关；TTS 音色、ASR/LLM 服务的使用请遵守阿里云百炼的条款与配额。
- **第三方素材**：`firmware_mp/genshin_img.py` 是根据《原神》logo 生成的演示用像素点图，`firmware_mp/font16.py` 由 Windows 宋体渲染为 16×16 点阵，相关游戏名称/商标/字形版权归原权利人所有，本项目 MIT 许可不覆盖上述第三方内容，仅作个人学习演示，请勿商用。
- 硬件接线、供电需自行确认安全；把 5V/大电流接到 3.3V 引脚可能损坏板子。

## License

[MIT](LICENSE)
