# 小千千从零搭建完整清单（电脑无任何环境版）

> 目标：一台干净 Windows 电脑 + 一套 ESP32-S3 硬件，从买零件到能对话、能点歌、能控灯、能睡眠唤醒。
> 总预算约 50~150 元（不含电脑），纯新手按步骤约 3~6 小时。

---

## 一、需要购买什么（硬件清单）

### 必买
| 物品 | 搜索关键词 / 规格 | 参考价 | 说明 |
|---|---|---|---|
| ESP32-S3 小智 AI 组合套件 | 淘宝「虾哥小智AI组合套件 ESP32-S3 N16R8」或「ESP32-S3 语音开发套件 扩展板」 | 40~110 元 | 要含：ESP32-S3 开发板（带 PSRAM，N16R8 最好）+ 扩展板 + INMP441 麦克风 + MAX98357A 功放 + 小喇叭 + WS2812 灯珠 |
| USB 数据线 | Type-C 数据线（**必须能传数据**，很多充电线只有电源线） | 5~15 元 | 之前翻车就翻在这：插上电脑没 COM 口，90% 是线的问题 |
| 5V/2A 充电头或充电宝 | 任意手机充电头 | 已有 | 独立运行用；调试时插电脑 USB |
| 手机 | 开 2.4GHz 热点 | 已有 | 热点不能是纯 5GHz；iPhone 要开“最大兼容性” |

### 可选升级（按兴趣买）
| 物品 | 用途 | 参考价 |
|---|---|---|
| 1.54 寸 IPS 彩屏（ST7789，SPI，240×240，8 针，无触摸）**（已实现）** | 表情头像/状态/歌名/进度条显示，直插扩展板 8 针 TFT 座 | 15~30 元 |
| OV2640/OV3660 摄像头模块（或直接买 ESP32-S3-CAM 板） | 视觉对话（“你看到了什么”） | 15~50 元 |
| SG92R 小舵机 ×2 | 点头/转头/摇尾巴 | 15~25 元/个 |
| 面包板 + 杜邦线 | 自己搭电路/加传感器 | 5~10 元 |
| 3D 打印或纸盒外壳 | 变身桌面摆件 | 0~50 元 |
| 温湿度传感器（DHT11/AHT20） | 问“现在多少度” | 5~10 元 |

> 不需要：树莓派、Jetson、声卡、功放板（套件已含）。本方案 **PC 当大脑**，板子只做耳朵嘴巴和灯。

---

## 二、需要安装哪些软件（电脑端）

按顺序装，全部免费：

| 软件 | 用途 | 验证命令 |
|---|---|---|
| **Python 3.11 / 3.12**（64 位） | 跑 PC 大脑 brain.py | `python --version` |
| **ffmpeg**（full build） | mp3 转 16k wav、TTS 转码 | `ffmpeg -version` |
| **Git**（可选） | 下载开源参考项目 | `git --version` |
| **esptool**（pip 装） | 给 ESP32 刷 MicroPython 固件 | `esptool.py version` |
| **Thonny**（可选，新手推荐） | 图形化烧录固件 + 看 REPL/串口 | 打开能看到板子文件 |
| **Qoder 或其他代码编辑器**（可选） | 改代码 | — |
| 串口/视频工具 | 录 B 站视频用 OBS（可选） | — |

Python 依赖（建独立环境后 pip 装）：
```powershell
python -m venv tools\.venv
tools\.venv\Scripts\python.exe -m pip install -U pip
tools\.venv\Scripts\python.exe -m pip install requests zhconv pyserial faster-whisper
```
- `requests`：调云端 API（必需）
- `zhconv`：繁简转换（必需）
- `pyserial`：串口抓日志/推固件（调试必需）
- `faster-whisper`：本地 ASR 离线兜底（可选，不装则只用云端识别；装了启动会慢，默认云端模式不加载）

---

## 三、需要从官网下载什么

| 资源 | 官网 / 地址 | 选哪个文件 |
|---|---|---|
| Python | https://www.python.org/downloads/ | Windows installer (64-bit)，安装时勾 **Add python.exe to PATH** |
| ffmpeg | https://ffmpeg.org/download.html → Windows builds (gyan.dev) | `ffmpeg-release-full.7z`，解压到 `D:\Tools\ffmpeg`，把 `D:\Tools\ffmpeg\bin` 加入 PATH（本项目 brain.py 默认写死 `D:\Tools\ffmpeg\bin\ffmpeg.exe`，放别处要改） |
| MicroPython 固件 | https://micropython.org/download/ESP32_GENERIC_S3/ | 看板子 PSRAM 类型选 **Octal-SPIRAM** 版本（N16R8 = Octal；v1.29.0 实测可用） |
| esptool | `pip install esptool` | — |
| Thonny | https://thonny.org/ | Windows installer（可选） |
| USB 转串口驱动（仅不识别时） | WCH CH343：https://www.wch.cn/downloads/CH343SER_EXE.html ；CP210x：https://www.silabs.com/developers/usb-to-uart-bridge-vcp-drivers | 原生 USB 口（VID 303A）免驱，一般不用装 |
| 小智开源项目（进阶参考） | https://github.com/78/xiaozhi-esp32 ；文档 https://xiaozhi.dev/ | 后续加屏幕/摄像头/MCP 时参考 |

---

## 四、需要从阿里云获取什么

1. **注册阿里云账号**（手机号）→ 在账号中心完成 **实名认证**（支付宝刷脸，十几秒；不认证无法创建 API Key、领不到免费额度）。
2. **开通百炼大模型服务**：登录 https://bailian.console.aliyun.com/ ，同意协议点开通；地域选 **华北 2（北京）**（新人免费额度在华北 2 生效，跨地域 Key 会鉴权失败）。开通免费，调用按量；新用户通常每个模型约 100 万 tokens 免费额度、90 天有效（以页面展示为准），本项目够玩很久。
3. **创建 API Key**：右上角「API-KEY 管理」→ 创建新的 API Key → 复制 `sk-...`（只显示一次）。
4. **需要确认可用的模型**（在百炼「模型广场」搜一下是否开通/有额度）：
   - 语音识别：`qwen3-asr-flash`
   - 对话：`qwen-plus-character`（人设模型，稳定）；模型广场如没这个，用 `qwen-plus` + persona.txt 代替
   - 语音合成：`qwen3-tts-flash`（音色 Cherry）
   - 兼容地址：`https://dashscope.aliyuncs.com/compatible-mode/v1`
5. **保存 Key（安全铁律）**：
   - 只写进 `server/.env` 一行：`DASHSCOPE_API_KEY=sk-你的key`
   - 不写进固件、不截图、不发群、不提交 GitHub；`.env` 加进 `.gitignore`
   - 一旦泄露：百炼控制台删除旧 Key 重建
   - 想省钱/限额：在百炼控制台设置消费限额

---

## 五、每一步具体怎么做 + 每步产出

### Step 0：电脑环境（约 30 分钟）
1. 装 Python（勾 Add to PATH）；装 ffmpeg 并加 PATH；`pip install esptool`。
2. 打开 PowerShell 验证：
   ```powershell
   python --version
   ffmpeg -version
   esptool.py version
   ```
3. 把本项目仓库克隆或解压到任意目录，建 venv 装依赖（见上）。
**产出**：三条命令都有版本输出；`.venv` 目录创建成功。
**卡住怎么办**：`python 不是内部命令` → 重装 Python 勾 PATH 或重启终端；`ffmpeg 不是内部命令` → PATH 没加对，或直接放到 `<ffmpeg目录>\bin\ffmpeg.exe`。

### Step 1：买硬件 + 接线（等快递 + 20 分钟）
接线表（小智扩展板标准引脚，本项目已验证）：
| 模块 | 引脚 |
|---|---|
| INMP441 麦克风 WS / SCK / SD | GPIO 4 / 5 / 6 |
| MAX98357A 功放 BCLK / LRC / DIN | GPIO 15 / 16 / 7 |
| MAX98357A VIN | 接 **3.3V**（别接 5V） |
| 喇叭 | 功放绿色接线端子（拧开插线拧紧） |
| WS2812 RGB 灯 | GPIO 48 |
| 1.54" 彩屏 SCL / SDA / RES / DC / CS / BLK | GPIO 21 / 47 / 45 / 40 / 41 / 42（扩展板 8 针 TFT 座直插，SPI(1)，40MHz） |
| 舵机（可选） | GPIO 14 |
> 用扩展板就是排针直插，不用焊；用面包板按上表飞线。
**产出**：板子 USB 插电脑，设备管理器 →「端口(COM 和 LPT)」出现 `USB 串行设备 (COMx)` 或 `USB JTAG/serial debug unit (COMx)`；PowerShell `python -c "import serial.tools.list_ports as lp; print([p.device+' '+p.hwid for p in lp.comports()])"` 能看到 `VID:PID=303A:4001`。
**调试**：没出现 → 换**数据线**/换 USB 口（别用扩展坞）/按住 BOOT 再按 RESET 进下载模式；仍不行装驱动或用 Thonny 识别。

### Step 2：烧录 MicroPython 固件（10 分钟）
1. 下载 `ESP32_GENERIC_S3` Octal-SPIRAM 固件 `.bin`。
2. 命令行（把 COM10 换成你的口）：
   ```powershell
   esptool --chip esp32s3 --port COM10 erase_flash
   esptool --chip esp32s3 --port COM10 write_flash -z 0x0 ESP32_GENERIC_S3-xxxx-OCTAL.bin
   ```
   （或 Thonny → 运行 → 配置解释器 → MicroPython(ESP32) → 端口 COM10 → 安装/更新 MicroPython → 选下载的 bin）
**产出**：串口/Thonny 看到 `MicroPython v1.29.0 on ... ESP32S3 module with Octal-SPIRAM` 和 `>>>`。
**问题**：连不上 → 手动进下载模式（按住 BOOT 点按 RESET 松开 BOOT）再刷；`Invalid head of packet` → 波特率降 `-b 115200`。

### Step 3：部署板端代码（15 分钟）
1. 改 `firmware_mp/config.py`：`SSID`、`PASS` 填手机热点（2.4GHz），`HOST` 随便填 `192.168.1.100`（会自动发现），`PORT=8000`。
2. 推文件到板子：
   ```powershell
   set SER_PORT=COM10
   tools\.venv\Scripts\python.exe tools\push_file.py firmware_mp\config.py config.py
   tools\.venv\Scripts\python.exe tools\push_file.py firmware_mp\screen.py screen.py
   tools\.venv\Scripts\python.exe tools\push_file.py firmware_mp\font16.py font16.py
   tools\.venv\Scripts\python.exe tools\push_file.py firmware_mp\main.py main.py
   ```
3. 串口发 `Ctrl-D` 软重启（或按板子 RESET）。
**产出**：串口打印 `SCREEN ready 240x240 spi=40000000` 和 `BOOT voice assistant -> http://...:8000 rc=... vol=0`，屏幕亮灰底「连接中」；此时大脑没开，板子红灯并循环重试，这是**正常**的。
**调试**：用 `tools\serial_capture.py --seconds 30 --reboot --port COM10` 抓日志；`REC 1500 ms` 表示听到了声音；`ERR OSError` 表示大脑没开/同网段不对。

### Step 4：配置并启动 PC 大脑（20 分钟）
1. `server/.env` 写入：
   ```
   DASHSCOPE_API_KEY=sk-你的key
   ```
2. 编辑 `server/persona.txt` 写人设（示例见 `server/persona.txt` 或 Skill 参考），要点：短句、不要括号动作描写、称呼用户。
3. 把 mp3 放到 `qwDXJ/mp3/`（文件名=歌名，如 `power.mp3`）。
4. 双击 `server/启动大脑.bat`。
**产出**：黑框出现：
```
qwen : qwen-plus-character | key: loaded
asr  : qwen3-asr-flash (cloud) ...
songs: ... (3 files)
listen : 0.0.0.0:8000 (LAN ip 192.168.x.x)
[warm] songs + canned tts ready
```
浏览器打开 `http://localhost:8000/status` 返回 JSON；此时板子 1~2 秒内红灯变待机，串口打印 `HOST ... (discovered)`、`HELLO ...`、`READY`。
**调试**：`key: MISSING!` → `.env` 没放对/有空格；中文乱码 → 用 bat 启动（已设 UTF-8）；TTS 报超时 → 网络问题重试或看百炼额度；想离线测大脑：`POST http://localhost:8000/text` 发 `{"text":"开灯"}` 看返回。

### Step 5：端到端联调（20 分钟，按清单打勾）
- [ ] 对板子说「开灯」→ 红/灭变化 + 语音回应；说「关灯」→ 灭
- [ ] 「随便放首歌」→ 放歌；「我想听《X》」→ 指定歌；说错名 → 人设兜底
- [ ] 放歌中说「下一首」「换一首」「别放了」「大声点」「小声点」→ 5 秒内生效
- [ ] 浏览器开 `http://localhost:8000/` 输入文字 → 放歌时入队生效；空闲时网页直接说话
- [ ] 「先去睡觉」→ 回应后灯灭、屏幕变夜空闭眼「睡觉中」且不再乱触发；「醒醒，醒醒」/「小千千」/「起床」→ 唤醒回应
- [ ] 屏幕跟随状态切换：待机粉底眨眼 / 在听蓝底 / 思考中黄底 / 说话中绿底 / 放歌紫底显歌名+进度条 / 睡觉深蓝夜空；右上角灯指示随开关灯变色
- [ ] 聊 5 轮记住上文；拔电重插能自动恢复；断热点重连
**产出**：以上全过 = 第一版完成，可拍视频。
**调试**：放歌重启（`rc=5`）→ 音量/供电，调增益或换 5V/2A 电源；没反应看串口 `MIC ready baseline=` 是否异常（>60000 环境太吵或接线松）；识别不准 → 看大脑日志 `[asr]` 原文，给触发词补 ASR 错字变体。

### Step 6：收尾（可选）
- 拷一份项目到 U 盘/网盘备份；把 `.env` 从任何要分享的压缩包里排除。
- 按 `docs/哔哩哔哩视频脚本.md` 拍演示视频；按 Skill `esp32-voice-companion` 复用整套流程。

---

## 六、常见故障速查表

| 症状 | 最可能原因 | 解决 |
|---|---|---|
| 插上电脑没 COM 口 | 充电线 / 口无数据 / 没进下载模式 | 换数据线、直插主板 USB 口、BOOT+RESET |
| 串口一直红灯，不 READY | 大脑没开 / 热点不同网段（手机开了 AP 隔离）/ 防火墙拦 8000 | 先开大脑；电脑和板子同热点；Windows 防火墙允许 Python 入站；检查 `[hello]` 日志 |
| `MIC ready baseline` 很大或一直不触发 | 环境吵/麦克风松/焊点虚 | 重插 INMP441 排针，安静环境重启 |
| 放歌一半板子重启 (`rc=5`) | 功放耗电拉垮 3.3V / 音量太大 | 充电宝或 5V/2A 供电；调小音量/增益 |
| `OSError(116)` 超时 | 大脑没响应/首次加载慢 | 确认大脑黑框在跑；板子 socket 超时已设 35s |
| 回复很慢（>10s） | 云端网络慢 / TTS 超时 | 换网络；看 `[tts] fail`；确认没走本地 whisper（`ASR_MODE=local` 才会） |
| ASR 识别出奇怪句子 | 环境噪声/音乐被录进去 | 靠近说话；看 `tools/testdata` 用 PC 放测试音频验证链路 |
| 找不到歌 | 歌名不一致/没放 mp3 | 文件放 `qwDXJ/mp3/`，文件名即歌名；重启大脑预转 wav |
| 网页控制台 404/打不开 | 大脑没开/端口被占用 | `http://localhost:8000/status` 测试；关掉占用 8000 的程序 |
| 中文乱码 | 终端不是 UTF-8 | 用 `启动大脑.bat`，或 `set PYTHONIOENCODING=utf-8` |
| 屏幕全黑/无背光 | SPI 口/排针/跳帽不对 | 必须 SPI(1)、40MHz、引脚 21/47/45/40/41/42；检查 8 针座方向与丝印「接TFT大屏幕 需拔下跳帽」旁跳帽；看串口 `SCREEN ready` |
| 屏幕花屏/颜色反了 | RGB565 字节序/INVON | framebuf 颜色要 `_sw()` 高低字节互换；初始化要有 `0x21` INVON |
| 睡着了叫不醒 | 唤醒词太严/ASR 网络失败/睡眠阈值太高 | 已放宽：唤醒含“醒”字/叫小千千/起床/别睡，睡眠阈值 `(5,38000)`、`need_above=3`，云端 ASR ConnectionError 重试一次；实在不行复位板子 |
| 新增中文歌名显示空白 | 字库没有该字 | 改 `tools/gen_font16.ps1` 码点列表重跑，推 `font16.py` 上板 |
| 密钥丢失/泄露 | — | 百炼控制台删旧建新，更新 `.env`，重启大脑 |

---

## 七、关键参数与文件速查

- 引脚：麦克风 WS4/SCK5/SD6；功放 BCLK15/LRC16/DIN7；RGB 48；舵机 14；彩屏 SCL21/SDA47/RES45/DC40/CS41/BLK42（SPI(1) 40MHz）
- 屏幕：ST7789 240×240 RGB565 全屏帧缓冲 115KB，`screen.show(state)` / `show_song` / `set_progress` / `set_lamp` / `tick`；字库 `font16.py` 16×16 点阵（`tools/gen_font16.ps1` 生成）
- 协议：HTTP :8000，UDP 发现 :8002；`POST /voice[?playing=1|?mode=sleep]`、`POST /text`、`GET /cmd`、`POST /control`、`GET /`、`GET /status`、`GET /audio/<wav>`
- 模型：ASR `qwen3-asr-flash`；对话 `qwen-plus-character`；TTS `qwen3-tts-flash`（Cherry）
- 目录：`firmware_mp/`（板端）、`server/`（大脑+人设+缓存）、`tools/`（推文件/抓串口/测试音频）、`qwDXJ/mp3/`（歌单）、`docs/`（教程/脚本）
- 常用命令：
  - 抓串口日志：`tools\.venv\Scripts\python.exe tools\serial_capture.py --seconds 60 --reboot --port COM10`
  - 推文件：`set SER_PORT=COM10 && tools\.venv\Scripts\python.exe tools\push_file.py firmware_mp\main.py main.py`
  - 测大脑文字：浏览器控制台 `http://localhost:8000/`
