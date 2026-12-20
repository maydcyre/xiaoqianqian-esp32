---
name: replicate-voice-timbre
description: 仿制/克隆任意声线并接入本地语音陪伴项目：识别参考声源（Windows/浏览器本地朗读 TTS、Edge 在线自然音、阿里云 TTS、视频台词、真人录音）→ 采集清洗参考音频与文本清单 → 用 GPT-SoVITS 微调或 CosyVoice2 / IndexTTS2 / F5-TTS 零样本、RVC 变声做声线复刻 → 本地 TTS 服务部署、A/B 验收 → 接入小千千 ESP32 语音陪伴的 brain.py（/audio 缓存、设置页音色、离线回退）。当用户说想仿制/复刻/克隆某个声线、觉得云端 TTS 音色不行想换本地声音、想把浏览器/系统朗读声搬到板子或网页、想给虚拟角色做专属语音时使用。
---

# 仿制任意声线（Voice Timbre Replication）

## 0. 先弄清「本地声音」是什么（2026-12-19 实测）

小千千网页里的本地朗读，并不是我们训练的模型，而是**浏览器 Web Speech API → Windows 系统 TTS**：

- `server/web/app.js` 的 `speakText()`：`speechSynthesis.speak(new SpeechSynthesisUtterance(text))`，`lang='zh-CN'`，`rate=1.04`，`pitch=1.12`，从 `getVoices()` 里按 `/xiaoxiao|xiaoyi|huihui|yaoyao|tingting|晓晓|晓伊|慧慧|瑶瑶/` 优先挑。
- Windows Chrome `getVoices()` 实测：`Microsoft Huihui`（zh-CN，默认，被选中）、`Microsoft Kangkang`、`Microsoft Yaoyao`，`localService=true`；Windows SAPI 装的是 `Microsoft Huihui Desktop` + `Microsoft Zira Desktop`，OneCore 里另有 Huihui/Kangkang/Yaoyao。Edge 在多台 Windows 上会多出「晓晓/云希」等 Online Natural 声音，更好听但依赖网络（以本机实际列表为准）。
- 所以「本地声音 = 慧慧（Huihui）读得稍快一点（+4%）、音调稍高一点（+12%）」。它只存在于浏览器里，**板子放不了**；要搬到板子上、或换成任意声线，就得把它（或别的参考声）克隆/蒸馏成可本地合成的 TTS，接入 `brain.py`。
- 为什么听起来比 `qwen3-tts-flash` 舒服：系统 TTS 是干净干声、音高自然，而我们网页给 Huihui 加了 `pitch 1.12` 提亮、`rate 1.04` 提节奏，恰好贴近「千问大小姐」的俏皮感。**换声线时先复刻这个「干声 + 语速/音调微调」配方，而不是只换模型。**

快速确认当前机器有哪些声音：

```powershell
# SAPI 声音
Add-Type -AssemblyName System.Speech
(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() | ForEach-Object { $_.VoiceInfo.Name }
# OneCore 声音
Get-ChildItem 'HKLM:\SOFTWARE\Microsoft\Speech_OneCore\Voices\Tokens' | ForEach-Object { $_.PSChildName }
```

Chrome 实际可用声音用 headless CDP 跑 `speechSynthesis.getVoices()` 确认（Edge 另开测）；`edge-tts --list-voices` 可看 Edge 在线自然音列表。实测环境：**NVIDIA GeForce RTX 4060 Laptop 8GB**，够跑 GPT-SoVITS 微调和各零样本模型（8GB 显存级别即可，无 GPU 会很慢）。

## 1. 总流程（五步）

1. **选参考音源**：优先干净干声（系统 TTS / Edge 自然音 / 阿里云 TTS 导出）> 视频/动漫纯人声 > 带噪录音（需分离）。
2. **采数据**：零样本要 3~10 秒 + 精确文本；微调要 10~60 分钟 + 逐句文本。数据放项目仓库外的独立目录 `<voice-data>\<voice>\`，**别塞进 esp32 仓库**。
3. **选引擎**：要快 → 零样本（CosyVoice2 / IndexTTS2 / F5-TTS）；要最像、长期用 → **GPT-SoVITS 微调**（中文首选）；只想给现成 TTS 换壳 → RVC。
4. **合成验收**：固定 10 句测试集 A/B 听感 + ASR 回转测试，再决定部署成 HTTP 服务。
5. **接入小千千**：`brain.py` 加本地 TTS 后端 + 缓存 + 设置页音色 + 阿里云回退；板子零改动（仍取 `/audio/<hash>.wav`）。

> 伦理底线：真人声线必须本人同意；动漫/游戏/公众人物声线只用于个人自娱，不公开分发、不商用、不冒充。不要在 Skill/文档/仓库里保存来源不明的真人音频。

## 2. 参考音频怎么采

### A. 从 Windows 本地 TTS 采（最干净，推荐用来复刻本机 Huihui 等）

用 PowerShell `System.Speech` 批量合成 WAV，一行一句、文本与音频一一对应：

```powershell
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.SelectVoice('Microsoft Huihui Desktop')
$s.Rate = 1        # SAPI 的 -10..10，1 ≈ 比默认快约 10%；想要网页同款可先用 ffmpeg 微调
$i = 0
Get-Content -Encoding UTF8 lines.txt | ForEach-Object {
  if ($_.Trim()) {
    $i++
    $s.SetOutputToWaveFile(("<voice-data>\raw\line{0:d4}.wav" -f $i))
    $s.Speak($_)
  }
}
$s.Dispose()
```

- 文本库：让 LLM 生成 100~500 句覆盖**陈述/疑问/感叹/撒娇/生气/短句/长句/数字/英文/语气词（呀、啦、哼、嘛）**的句子，跟角色人设同风格；训练集按行存 UTF-8（无 BOM）`lines.txt`，台词与音频严格一一对应。
- 网页里那层「rate 1.04 / pitch 1.12」：SAPI 直接采是原速原调；想要同款音色可先用 ffmpeg 轻微变速/变调后再合成（`asetrate=44100*1.12,aresample=44100,atempo=0.892` 之类），或训练后推理时再调参考音频，别两边都改。
- 注意：Chrome 里名字是 `Microsoft Huihui`，PowerShell `SelectVoice` 用 SAPI 名 `Microsoft Huihui Desktop`；`Kangkang`/`Yaoyao` 属 OneCore，SAPI 可能选不到，用 Edge 或读 OneCore Token 走 WinRT 合成。

### B. Edge 在线自然音（更接近真人，需网络）

```bash
pip install edge-tts
edge-tts --list-voices | grep zh-CN
edge-tts --voice zh-CN-XiaoxiaoNeural --text "哼，本小姐才不是特意等你的呢。" --write-media out.mp3
```

批量循环生成后统一 `ffmpeg -i out.mp3 -ac 1 -ar 24000 out.wav`。适合当「微调数据集」或「零样本参考」。

### C. 视频/动漫/真人台词

- 用 UVR5 / Demucs 分离人声（不要只用 ffmpeg 低切，混响和 BGM 会被一起学进去），导出干声。
- `ffmpeg` 批量转单声道 WAV 并按静音切片（`silencedetect` 或 GPT-SoVITS WebUI 0a 切片）；过滤 <1s、>12s、爆音/多人重叠片段。
- 零样本：挑 3~10 秒、无 BGM、无笑声中断的清晰句，手写/ASR 转写文本并**逐字校对**。
- 微调：10~60 分钟同一声线干净语音；每段 1~10 秒最佳；用 faster-whisper / FunASR 转写后人工抽查。

## 3. 引擎选择

| 引擎 | 参考量 | 特长 | 适合 |
|---|---|---|---|
| **GPT-SoVITS v2/v2Pro** | 1 分钟起微调；5~10 秒零样本 | 中文最像、音色还原高、社区整合包成熟 | 长期陪伴声线、把 Huihui/晓晓 之类干净声线「搬」下来 |
| **CosyVoice2-0.5B** | 3~15 秒零样本 | 稳定、支持 instruct 语气 | 快速试声线、多角色 |
| **IndexTTS2** | 5~15 秒零样本 | 中文情感表现强 | 需要娇/凶/开心等情绪 |
| **F5-TTS** | 5~15 秒零样本 | 部署简单、英文好 | 快速验证 |
| **Fish-Speech** | 10~30 秒 | 多语种 | 备选零样本 |
| **RVC** | 10 分钟+ | 语音转语音，保节奏保语气 | 已有好 TTS，只换音色外壳；或做唱歌/变声 |
| 云 API（CosyVoice 复刻等） | 10 秒~ | 省事 | 用户想省 GPU 时，但音色/成本受平台约束 |

决策：**先零样本 10 分钟试听（3~4 个引擎横向比），选定后用 GPT-SoVITS 微调做正式版**。干净的单说话人 TTS 语料是理想训练集，微调后往往 9 成以上像。

## 4. GPT-SoVITS 微调标准操作

1. 环境：独立 venv（Python 3.10/3.11）+ PyTorch CUDA；Windows 可优先用官方整合包；装到仓库外的目录（如 `<tools-dir>\GPT-SoVITS\`），不污染 `esp32` 项目。确认 `nvidia-smi` 正常。
2. 数据：`GPT-SoVITS/dataset/<name>/` 放 WAV（单声道、去噪、1~10 秒/段）+ 同名 `.list`（`音频路径|说话人|zh|文本`）。在 WebUI：
   - 0a 按静音切片 → 0b/0c ASR 打标（中文选 FunASR 或 Whisper）→ 人工抽查改错字 → 1a 文本/音素格式化。
   - 文本必须跟音频逐字一致（多字少字/标点错位会让音色跑偏、语调怪）。
3. 训练（1 页）：底模选当前版本对应 s1 bert + s2G；SoVITS 8~15 epoch、GPT 10~20 epoch（语料少别过拟合）；8GB 显存显卡用较小 batch（2~4），开显存节省；记录 `logs/<name>/` 里产出权重。
4. 推理（1 页）：加载 GPT/SoVITS 权重；参考音频选 3~10 秒干净同语言句 + **精确参考文本**；`text_lang=zh`、`prompt_lang=zh`；固定 seed 做对比，别乱拉高 temperature/top_k/top_p。
5. 起 API：`python api_v2.py -a 127.0.0.1 -p 9880 -c GPT_SoVITS/configs/tts_infer.yaml`；用 `/tts`（GET/POST，字段含 `text`、`text_lang`、`ref_audio_path`、`prompt_text`、`prompt_lang`、`media_type=wav`，以当前 `api_v2.py` 文档为准）拿到 WAV。首次请求会加载模型，慢 10~30 秒；之后中端独显上单句约 0.3~1 秒。
6. 验收：
   - 10 句固定测试集（问候、傲娇、生气、开心、疑问、数字金额、英文、长句、语气词、急口令）A/B 对比原声。
   - ASR 回转（whisper/qwen3-asr）确认字词准确率；人工听：像不像、有没有电音/哑音、句尾吞字、长句破音。
   - 保存最佳参考音频 + 参考文本 + 权重路径 + 参数到 `D:\voice-clone\<voice>\README.txt`，并记录最终移植脚本。

## 5. 接入小千千 `server/brain.py`

板子端完全不用改：它只请求 `/audio/<name>.wav`。改大脑：

1. 新增本地声线配置（示例用 env 或 `server/settings.json` 扩展，不写死密钥）：
   - `LOCAL_TTS_URL=http://127.0.0.1:9880/tts`
   - 一张 `LOCAL_TTS_VOICES = {"HuihuiClone": {"ref_audio": "...", "prompt_text": "...", "prompt_lang": "zh"}}` 表；声线名简洁英文/拼音。
2. 抽一个 `_tts_local_wav(text, voice)`：POST/GET 本地 `/tts` → 拿 wav bytes → 写临时文件 → 走现有 ffmpeg 管线转 16k 单声道 s16 + 响度对齐 → 返回最终 wav bytes；**缓存 key 包含 `voice + 参考音频哈希 + 文本`**（复用 `server/cache/tts_*.wav` 机制），避免换参考后命中旧缓存。
3. 在 `tts_wav()` / `_tts_wav_path()` / `_tts_rest_path()` 分流：`voice in LOCAL_TTS_VOICES` → 本地；否则走现在的 DashScope `qwen3-tts-flash`。本地超时/连接失败/异常时 `print("[tts] local fail ...")` 并自动回退云端，别让聊天卡死或无声。
4. 设置页音色：`GET /settings` 的 `voices` 把本地声线拼进去（可加 `voice_kind: "local"|"cloud"` 供前端标注）；`POST /settings` 校验改为 `voice in TTS_VOICES or voice in LOCAL_TTS_VOICES`；`app.js` 下拉直接用返回的 `voices`，无需改协议结构。
5. 预热门：`main()` 预热常用话术时用本地声线合成一遍；启动/重启命令同现有（`PYTHONIOENCODING=utf-8 tools/.venv/Scripts/python.exe -u -X utf8 server/brain.py`，后台任务 timeout 设 7200000）。
6. 验证链路：`POST /settings {"voice":"HuihuiClone"}` → `POST /text` 一句 → `/audio/<hash>.wav` 可播 → 板子 `/cmd` 收到相同 audios → 网页「设置/状态」显示当前声线；再杀掉本地 TTS 进程确认自动回退云端、日志有 `local fail`。
7. 网页「▶ 听语音」播放的是 brain 返回的 `/audio/`，所以板子和网页自动统一成克隆声线；云直连（无本地服务）仍走浏览器 `speechSynthesis`，不受影响。

## 6. 常见坑

- 参考音带 BGM/混响/电流声 → 克隆一起带；必须先分离干声、去噪、归一化。
- 参考文本与音频不一致 → 音色漂移、怪声、拖音；逐字校对。
- 训练语料全是单一朗读腔 → 说话没情绪；台词库要覆盖情绪和句尾语气词，必要时推理时按心情切不同参考音频（如「开心参考 / 生气参考」）。
- 切片太碎或太长（<0.5s / >15s）都伤效果；以 1~10 秒、句尾完整为宜。
- 零样本参考 3~10 秒最稳；太短音色不稳，太长变慢且容易带进参考句的语调。
- 显存 OOM：降 batch、开 fp16/低显存模式、关掉占显存的程序；CPU 推理很慢，别在无 GPU 机器上硬跑。
- 生成参数乱调会跑偏；固定种子做 A/B，只改一个变量。
- 把数据集/模型权重留在仓库外的 `<voice-data>\`；项目仓库里只放接入脚本/配置路径说明，避免仓库膨胀。
- 延迟敏感场景（ESP32 聊天）优先本地 TTS：无 TLS/云端排队，带 GPU 的机器上通常比云端快；但首句需预热，否则第一条会等模型加载。

## 7. 验收清单

- [ ] 弄清了「好听的原声」来自哪个引擎/参数（如 Huihui + rate 1.04 / pitch 1.12）
- [ ] 参考音频为干声、时长合规、文本逐字校对
- [ ] 零样本横向试听已做，正式声线微调完成，10 句测试集 A/B 与原声接近、ASR 回转准确
- [ ] 本地 TTS API 常驻（:9880 等），重启后可自动拉起或有启动脚本
- [ ] `brain.py` 本地声线可选中、缓存按声线+参考区分、本地挂掉自动回退阿里云且日志可查
- [ ] 板子与网页能听到同一声线；`/status`、设置页、`GET /settings` 显示正确
- [ ] 真人声线已获得同意；角色声线仅个人使用

## 参考项目（GitHub 搜索）

- GPT-SoVITS：`RVC-Boss/GPT-SoVITS`（中文微调首选，WebUI + `api_v2.py`）
- CosyVoice：`FunAudioLLM/CosyVoice`（零样本 + instruct）
- IndexTTS：`index-tts/index-tts`（中文零样本情感）
- F5-TTS：`SWivid/F5-TTS`；Fish-Speech：`fishaudio/fish-speech`
- RVC：`RVC-Project/Retrieval-based-Voice-Conversion-WebUI`（变声/换壳）
- 人声分离：UVR5 / `facebookresearch/demucs`；素材下载：`edge-tts`；转写：faster-whisper / FunASR
- 本项目关联 Skill：`esp32-voice-companion`（小千千整体架构与 `brain.py` 协议）、`esp32-voice-feature-dev`（新增语音功能流程）
