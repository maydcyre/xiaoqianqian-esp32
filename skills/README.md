# Skills：把项目经验交给 AI 编程助手

这里放了 3 个可直接安装的 **Agent Skill**（纯 Markdown，无构建、无依赖），让 Qoder / Claude Code 等支持 Skills 的 AI 编程助手在改这个项目时，直接带着踩过的坑和验证流程干活。

| Skill | 用途 |
|---|---|
| [`esp32-voice-companion`](esp32-voice-companion/SKILL.md) | 从零搭建 / 改造整套机器人：硬件接线、MicroPython 板端、彩屏 UI、PC 大脑协议、流式 ASR、放歌控制、睡眠唤醒、排错速查 |
| [`esp32-voice-feature-dev`](esp32-voice-feature-dev/SKILL.md) | 给 `server/brain.py` 新增语音技能：独立模块、意图路由、防误抢、持久化设置、HTTP 接口、测试与重启流程 |
| [`replicate-voice-timbre`](replicate-voice-timbre/SKILL.md) | 克隆 / 仿制声线并接入项目：参考音频采集清洗、GPT-SoVITS 微调、CosyVoice2 / IndexTTS2 / F5-TTS 零样本、本地 TTS 服务与缓存回退 |

> 这些 skill 是给 **AI 助手**看的操作手册，不是给板子运行的代码；仓库本身的固件和大脑代码分别在 `firmware_mp/` 与 `server/`。

---

## 直接使用

### 方式一：安装到你的 Agent（推荐）

把 skill 文件夹复制到 Agent 的 skills 目录。Qoder 用户级目录是 `~/.qoder-cn/skills/`，其他支持 Agent Skills 的工具按各自文档放置（如 `~/.claude/skills/` 或项目内 `.claude/skills/`）。

```powershell
# Windows PowerShell（在仓库根目录执行）
$dst = "$env:USERPROFILE\.qoder-cn\skills"
New-Item -ItemType Directory -Force -Path $dst | Out-Null
Copy-Item -Recurse -Force skills\esp32-voice-companion, skills\esp32-voice-feature-dev, skills\replicate-voice-timbre $dst
```

```bash
# macOS / Linux / Git Bash
mkdir -p ~/.qoder-cn/skills
cp -r skills/esp32-voice-companion skills/esp32-voice-feature-dev skills/replicate-voice-timbre ~/.qoder-cn/skills/
```

装好后直接对 Agent 说需求即可，例如：

- 「按 `esp32-voice-companion` 帮我核对板子接线和固件流程」
- 「用 `esp32-voice-feature-dev` 给大脑加一个喝水统计语音功能」
- 「按 `replicate-voice-timbre` 把某个声线接到本地 TTS」

### 方式二：不安装，直接让 Agent 读文件

克隆仓库后，在对话里指明路径也能用：

> 请先读 `skills/esp32-voice-companion/SKILL.md`，再帮我排查放歌卡顿。

---

## 二次开发与创新

- **Fork 本仓库**，直接改 `skills/` 下的 Markdown；改完提交 PR 或自己留着用都行。
- **做新功能时顺手更新 skill**：用 `esp32-voice-feature-dev` 加完新技能后，把新模块、路由槽位、接口、坑写进对应 SKILL.md / `references/`，下一个人（或下一次的 AI）就能直接复用。
- **改硬件或屏幕**：改 `esp32-voice-companion/SKILL.md` 与 `references/hardware-protocol.md`，保持与实际引脚、协议一致。
- **换人设 / 换称呼**：默认称呼是「用户」；在 `server/persona.txt`、`server/brain.py` 等位置全局替换成你喜欢的昵称，并同步修改 `skills/esp32-voice-companion/references/persona-and-intents.md`。
- **做声线克隆**：遵守 `replicate-voice-timbre` 里的伦理底线——真人声线需本人同意，动漫/公众人物声线仅个人自娱，不公开分发、不商用、不冒充。
- 欢迎把新的 skill 目录（包含 `SKILL.md` 和 `references/`）一起提交上来。

---

## 目录结构

```
skills/
  README.md
  esp32-voice-companion/
    SKILL.md                       # 架构、接线、固件、大脑、协议、常见坑
    references/
      hardware-protocol.md         # 硬件细节与屏幕/协议实现要点
      persona-and-intents.md       # 人设与意图路由话术
      zero-to-one-checklist.md     # 从零买器件到跑通的完整清单
  esp32-voice-feature-dev/
    SKILL.md                       # brain.py 新增语音技能标准流程
    references/
      weather-ledger-walkthrough.md  # 记账 + 天气完整实录
  replicate-voice-timbre/
    SKILL.md                       # 声线克隆与接入全流程
```
