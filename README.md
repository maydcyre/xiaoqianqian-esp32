# 小千千 · ESP32 语音桌宠大小姐

用 **ESP32-S3 + MicroPython** 做身体，**PC Python 大脑**做脑子，**通义千问**做嘴和脑子，手搓一个能看、能听、能唱、能聊、能玩、会撒娇的桌面 AI 语音陪伴机器人。

- 板子只负责听、播、灯、屏和状态机；所有智能（ASR → 意图路由 → 人设 LLM → TTS / 歌曲）都在电脑上的 `server/brain.py`
- 1.54 寸彩屏像素头像 + 表情 + 小组件 HUD（时钟 / 今日记账 / 天气 / 好感度）
- 边说边上传的流式 ASR，硬指令 0.5~1 秒开口
- 网页控制台六页签：线上聊天 / 控制聊天 / 状态 / 账本 / 设置 / 调试（不启动大脑也能用浏览器直连阿里云）

| 待机 | 原神启动 | 放歌 | 睡觉 |
|---|---|---|---|
| ![idle](tools/preview/idle.png) | ![genshin](tools/preview/genshin.png) | ![song](tools/preview/song.png) | ![sleep](tools/preview/sleep.png) |

> 更多界面预览（5 种待机小表情、提醒气泡、小组件）在 `tools/preview/`。

---

## 功能特性

**语音交互**
- 开灯/关灯、音量三档、放歌 / 切歌 / 停歌、睡觉 / 唤醒（支持按板子 BOOT 键物理唤醒）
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

**音频与识别**
- 板端 VAD 录音（高通滤波 + 动态基线 + 自适应收尾），流式 chunked 上传 `POST /voice/stream`
- 大脑发现句尾静音 125ms 提前识别；云端 `qwen3-asr-flash` 与本地 GPU `faster-whisper` 并发竞速（hedge）
- 睡眠唤醒词专门竞速（云端只回「嗯」也能被本地救回）
- TTS `qwen3-tts-flash`（7 种音色），ffmpeg 转 16k 单声道并在尾部补 400ms 静音防止尾字被切；按文本 md5 缓存

**屏幕 UI**
- 240×240 RGB565 全屏帧缓冲，像素头像纯代码绘制（椭圆/线段/点），中文 16×16 点阵字库
- 状态：连接中 / 待机（眨眼、随机小表情、背光自动变暗）/ 在听 / 思考中 / 说话中（口型）/ 放歌（歌名+进度条）/ 原神启动（整屏 logo）/ 睡觉 / 送礼奶茶 / 不许加班 / 5 种提醒气泡 / 记完账「记好啦」小本子气泡
- 小组件：时钟、今日记账金币、天气图标、好感度爱心条（只局部刷新不闪屏）
- 好感度系统：夸/凶/记账/天气影响分值，三档表情与语气联动

**网页控制台**（`http://电脑IP:8000/`）
- 线上聊天（可切浏览器直连阿里云，Key 只存 localStorage）/ 控制聊天 / 状态 / 账本 / 设置（城市、音色、音乐文件夹、提醒日历、长期记忆、人设）/ 调试（11 组 65 条一键触发指令，可切「推给板子 / 只测大脑」看原始 JSON）

---

## 仓库结构

```
firmware_mp/         板端 MicroPython 固件
  main.py            VAD 录音、流式上传、播放/歌曲流、动作执行、/cmd 轮询、按键
  screen.py          彩屏 UI（状态、头像、小组件、气泡、背光）
  font16.py          16×16 中文字库（tools/gen_font16.ps1 生成）
  genshin_img.py     原神 logo RLE 点图（tools/gen_screen_image.py 生成）
  config.py          WiFi / 大脑地址配置（⚠ 改成你自己的）
server/              PC 大脑
  brain.py           HTTP :8000；ASR → 路由 → LLM → TTS；/voice/stream、/audio、/cmd、/status…
  ledger.py  weather.py  settings.py  memory.py  reminders.py  anniversary.py
  clock_qa.py  travel.py  nav.py  games.py  websearch.py  song_specials.py  mood.py  widgets.py
  persona.txt        人设提示词（可改）
  web/               网页控制台（无构建，原生 JS）
  .env.example       → 复制为 .env 填 DASHSCOPE_API_KEY
docs/                使用说明与教程 / 从零搭建完整清单 / 视频脚本 / 后续功能备选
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
| 喇叭 | 接功放绿端子；USB / 充电宝供电 |

> ⚠ 功放 VIN 一定要接 3.3V；如果放歌/连 WiFi 瞬间板子重启，把 `config.py` 的 `WIFI_TXPOWER` 保持为 8（默认值），并换短粗 USB 线。

---

## 快速开始

### 1. 准备
> 下面命令以 Windows 为例。macOS / Linux 把 `tools\.venv\Scripts\python.exe` 换成 `tools/.venv/bin/python`，启动大脑用 `python server/brain.py`（`server/启动大脑.bat` 仅 Windows）；ffmpeg 用系统包管理器安装并确保在 PATH 中（macOS `brew install ffmpeg`，Linux `sudo apt install ffmpeg`）；串口用 `SER_PORT` 指定（如 `/dev/ttyACM0` 或 `/dev/cu.usbmodem...`）。

- Python 3.11+、ffmpeg（加入 PATH）、[esptool](https://pypi.org/project/esptool/)、MicroPython v1.29.0 ESP32-S3 Octal-SPIRAM 固件
- 一个通义千问（阿里云百炼）API Key：https://bailian.console.aliyun.com/ → API-KEY 管理
- 手机 2.4GHz 热点（板子和电脑连同一个）

```powershell
# 在项目根目录建虚拟环境并装依赖
python -m venv tools\.venv
tools\.venv\Scripts\python.exe -m pip install -U pip
tools\.venv\Scripts\python.exe -m pip install requests faster-whisper zhconv pyserial lunardate
# 可选：有 N 卡想让本地 ASR 跑 GPU
tools\.venv\Scripts\python.exe -m pip install nvidia-cublas-cu12 nvidia-cudnn-cu12
```
> 没有 N 卡也能跑：本地 whisper 会自动回落 CPU（较慢，仅作兜底；主要走云端 ASR）。

### 2. 刷板子
1. 用 esptool 烧录 MicroPython 固件到 ESP32-S3。
2. 改 `firmware_mp/config.py`：填你的 `SSID`、`PASS`（`HOST` 随便填，板子会通过 UDP 广播自动发现电脑 IP）。
3. 推固件文件（`push_file.py` 会自动识别 ESP32 串口，也可设 `SER_PORT` 指定，如 PowerShell `$env:SER_PORT="COM5"`、macOS/Linux `SER_PORT=/dev/ttyACM0`；**先推 `genshin_img.py` 再推 `screen.py`**）：

```powershell
tools\.venv\Scripts\python.exe tools\push_file.py firmware_mp\genshin_img.py
tools\.venv\Scripts\python.exe tools\push_file.py firmware_mp\screen.py
tools\.venv\Scripts\python.exe tools\push_file.py firmware_mp\font16.py
tools\.venv\Scripts\python.exe tools\push_file.py firmware_mp\config.py
tools\.venv\Scripts\python.exe tools\push_file.py firmware_mp\main.py
```
推完在串口工具里按 `Ctrl-D` 软重启，看到 `SCREEN ready` → `WIFI OK` → `READY` → `MIC ready` 即可。

### 3. 配置大脑
1. 复制 `server/.env.example` 为 `server/.env`，填入 `DASHSCOPE_API_KEY=sk-你的key`；想用路径规划再填 `AMAP_KEY=你的高德Web服务Key`（可选，不配则导航句走兜底话术）。
2. （可选）编辑 `server/persona.txt` 改人设；把 mp3 放进 `qwDXJ/mp3/`（特殊歌需命名为 `原神启动.mp3`、`我想当救世主.mp3`、`去月球.mp3`、`我想自由.mp3`，或同名的 `.wav/.flac` 等）。
3. 双击 `server/启动大脑.bat`（或 `tools\.venv\Scripts\python.exe server\brain.py`），看到 `brain starting ... listen : 0.0.0.0:8000` 和 `[warm] songs + canned tts ready`。
4. 浏览器打开 `http://localhost:8000/` 使用网页控制台；手机连同一热点用 `http://电脑热点IP:8000/`。

### 4. 说说话
- 「开灯」「关灯」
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
# 纯规则/逻辑单元测试（多数不联网）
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

- [使用说明与教程](docs/使用说明与教程.md)：完整功能说明 + 从零搭建 + 排错 + 亮点
- [从零搭建完整清单](docs/从零搭建完整清单.md)：按步骤打勾的复刻清单
- [后续功能备选](docs/后续功能备选.md)：已完成项详情与可扩展方向
- [哔哩哔哩视频脚本](docs/哔哩哔哩视频脚本.md)：演示视频脚本与录制清单
- [Skills 使用与二次开发](skills/README.md)：把项目经验装进 AI 编程助手，或 Fork 后改造
- [硬件进阶方案](docs/硬件进阶方案.md)：G1 一体板 / G2 舵机 / G3 摄像头 / G4 本地 NPU 或小主机的选型、接线与风险（方案稿，待拍板）

---

## 注意事项

- **只在可信网络使用**：大脑服务监听 `0.0.0.0:8000` 且没有登录鉴权，同一 Wi-Fi 下的任何设备都能打开网页控制台、读写账本与长期记忆、改人设，并通过 `/text` 消耗你的 API 额度。不要在公共 Wi-Fi 下运行，也不要直接映射到公网。
- **API Key 只放 `server/.env`**，本项目不含任何真实 Key；请不要把 `.env` 提交到 git，也不要放进截图/视频。
- **音乐版权**：仓库不附带任何音乐文件，`qwDXJ/mp3/` 里的歌曲请自行准备（正版/无版权素材）。
- **个人数据不入库**：`memory.db`、`ledger.json`、`reminders.json`、`mood.json`、`settings.json`、`cache/`、串口日志等运行时文件已加入 `.gitignore`，首次运行会自动生成默认值。
- 本项目是个人学习/娱乐作品，与阿里巴巴通义千问官方无关；TTS 音色、ASR/LLM 服务的使用请遵守阿里云百炼的条款与配额。
- **第三方素材**：`firmware_mp/genshin_img.py` 是根据《原神》logo 生成的演示用像素点图，`firmware_mp/font16.py` 由 Windows 宋体渲染为 16×16 点阵，相关游戏名称/商标/字形版权归原权利人所有，本项目 MIT 许可不覆盖上述第三方内容，仅作个人学习演示，请勿商用。
- 硬件接线、供电需自行确认安全；把 5V/大电流接到 3.3V 引脚可能损坏板子。

## License

[MIT](LICENSE)
