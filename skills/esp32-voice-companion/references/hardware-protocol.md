# 硬件、协议与排错参考

## 硬件
- 板子：ESP32-S3（小智 AI 套件扩展板，MicroPython v1.29.0 ESP32-S3 Octal-SPIRAM），USB VID:PID `303A:4001`，通常枚举为 COM10。
- 麦克风 INMP441：WS=4 SCK=5 SD=6，左声道在 32bit 立体声帧里，`raw>>8` 到 24bit 尺度，再 `>>6` 到 16bit 输出。
- 功放 MAX98357A：BCLK=15 LRC=16 DIN=7；VIN 必须接 3.3V（5V 会带来底噪/复位风险）；SD 不接默认左声道+右声道混合。
- 灯：WS2812 单颗在 GPIO48。
- 彩屏：1.54" IPS ST7789 240×240，8 针（GND VCC SCL SDA RES DC CS BLK），无触摸；SCL=21 SDA=47 RES=45 DC=40 CS=41 BLK=42，**SPI(1)** 40MHz（SPI(2) 会复位）；扩展板 GT-44P-V1.2.1 的 8 针 TFT 座直插，丝印「接TFT大屏幕 需拔下跳帽」旁跳帽正常无需拔（全黑/无背光时检查排针方向与该跳帽）。
- 舵机：GPIO14（扩展板未引出，保留）。
- 串口：115200 波特；工具 `tools/serial_capture.py`、`tools/push_file.py`。

## 彩屏实现要点（firmware_mp/screen.py + font16.py）
- 全屏帧缓冲 `bytearray(240*240*2)` + `framebuf.FrameBuffer(..., RGB565)`；framebuf RGB565 走小端，所以绘制颜色都要 `_sw()` 字节互换，得到的原始缓冲区即显示用大端 RGB565，`0x2A/0x2B`(0..239) + `0x2C` 后用 `memoryview` 16KB 块 `spi.write`（40MHz 整屏约 60–120ms）。
- 初始化：复位 → `0x01` SWRESET → `0x11` SLPOUT → `0x3A [0x55]` → `0x36 [0x00]` → `0x21` INVON → `0x13` NORON → `0x29` DISPON；BLK 高电平点亮背光。`init()` 末要 `_draw(); _flush()` 显示初始「连接中」。
- 自绘图元：`_ellipse`（hline）、`_closed_eye`（弧线，happy=∩ 笑眼 / 非happy=∪ 闭眼）、`_star`、`_note`、`_text`（16×16 点阵 hline 行填充，字宽 16）。
- 状态：connect / idle / listen / think / speak / song / sleep；对应底色灰/粉/蓝/黄/绿/紫/深蓝夜空，待机 `tick()` 每 3.4s 眨眼 120ms；放歌 `show_song(name,total)` + 每 5s `set_progress(pos,total)`；右上台灯指示 `set_lamp(on)`；标题「小千千」。
- 头像为千问大小姐像素画（椭圆叠加）：蓝紫长发+刘海+侧辫、白贝雷帽+蓝圆徽章、白蝴蝶结+蓝流苏、紫瞳、白中式立领+蓝盘扣；sleep/connect 用暗/灰调色板。
- 字库 `font16.py`：`tools/gen_font16.ps1` 用 `.NET System.Drawing`（宋体 12pt、SingleBitPerPixel、阈值 R>90）生成 "码点hex:32字节hex "，覆盖 ASCII + 界面汉字 + 现有歌名；新增中文歌名先加码点重跑并推 `font16.py` 到板子。

## WAV 规格
- 板→大脑：16 kHz mono signed 16-bit PCM WAV，头 44 字节。
- 大脑→板：ffmpeg 转 `-ar 16000 -ac 1 -sample_fmt s16`；板子端只接受 16bit 单声道。

## 板端状态机
```
idle listen_and_record(sleep) ──语音──> POST /voice[?playing=1|?mode=sleep]
   ▲                                        │ JSON {action, kind, audios, song}
   │                                        ▼
   │              action: sleep→sleeping=True, LED off, screen sleep; wake→sleeping=False
   │              lamp_on/off→灯态+screen.set_lamp; vol_up/down→改 vol_adj 存 /vol.txt; stop_song→关闭流
   │              audios 含 /song_ → open_song(url) + screen.show_song(歌名) → 进入 song_play_step 循环（每 5s set_progress）
   │              其他 wav → screen.show("speak") + play_wav（TTS 回应）
   │              状态切屏：录音前 listen / 录完 think / 回 idle 或 sleep / 连 WiFi 失败 connect
   │
song_play_step ──播 5s──> poll_pause: GET /cmd（网页指令）→ listen_window 0.38s 麦克风
   ├─ 无事件 → 续播 5s
   ├─ cmd/voice → 返回事件给主循环 → POST /text?playing=1 或 /voice?playing=1 → 处理后按 _song 状态续播
   └─ 播完 → "SONG done" → 回 idle
```

## 音频增益
- TTS `shift = max(1, 2 - vol_adj)`，歌曲 `shift = max(1, 3 - vol_adj)`，`vol_adj ∈ [-1,1]`。
- 若板子播到一半重启（`rc=5` 软复位），优先调大 shift（衰减更多）或检查功放供电。

## 云端接口
- ASR：`qwen3-asr-flash`，OpenAI 兼容 `/chat/completions`，多模态 `content` 数组里放 `input_audio`（base64 data URI `data:audio/wav;base64,...`）。
- LLM：`qwen-plus-character`（系统提示=persona.txt，温度 0.85，max_tokens 200，保留最近 10 条历史）。
- TTS：`qwen3-tts-flash`（原生 `/api/v1/services/aigc/multimodal-generation/generation`，voice=Cherry），取 `output.audio.url` 下载转码。
- Key 只存 `server/.env`，启动时 `load_env()` 读入；任何日志、回复、文档不得输出 Key。

## 睡眠/唤醒
- 睡眠态板子阈值 `hi=max(38000,base*5)`、`lo=max(22000,base*3)`、`need_above=3`，上传带 `?mode=sleep`。
- 大脑睡眠态：文本含「醒」/角色名「小千千」/「起床」/「别睡」/ WAKE_TRIGGERS 任一 → `action=wake` + 预置唤醒话术；其余 `action=ignore`。
- 云端 ASR 抛 `requests.exceptions.ConnectionError` 时先 sleep 0.4s 重试一次再降级本地 whisper（避免 DNS 抖动直接 20s 卡顿）。
- 板子软重启（Ctrl-D/复位）后 `sleeping=False`，始终可作手动兜底叫醒。
- 单测：`POST http://localhost:8000/text?mode=sleep` body `{"text":"醒醒"}` 应返回 `action=wake`。

## 排错顺序
1. 串口有没有 `SCREEN ready 240x240 spi=40000000`、`BOOT ... rc=...`、`WIFI OK`、`HOST ... (discovered)`、`HELLO`、`READY`。
2. `MIC ready baseline=...` 是否稳定（正常几千~两万）；过高说明环境吵或接线松。
3. `POST /voice` 报错先看大脑控制台 `[asr] ...` 文本是否正确（cloud fail/retry/fallback 日志）。
4. `ERR OSError(...)` 多为大脑没开/超时；大脑会自动发现但需在热点同网段。
5. 板子不进 `READY` 反复重启：供电不足或功放增益过大。
6. 屏幕黑/花屏：SPI(1)? 引脚 21/47/45/40/41/42? `0x21` INVON? 颜色 `_sw()`? 排针方向/跳帽?
