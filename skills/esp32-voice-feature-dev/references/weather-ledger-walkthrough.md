# 实录：A1 语音记账 + A2 天气带伞（2026-12-19）

本文是 `esp32-voice-feature-dev` 的两个完整范例。要新增其他功能时照抄结构、换成自己的业务逻辑即可。

---

## 一、A1 语音记账（`server/ledger.py` + `brain.py`）

### 文件与数据

- `server/ledger.py`（解析/分类/台词/存储）
- `server/ledger.json`：`{"entries": [{"ts", "date": "YYYY-MM-DD", "item", "category", "amount", "src": "voice|web"}]}`
- 接口：`GET /ledger/summary` → `{"ok":1, "today","today_total","today_count","month_total","month_count","recent"(最近10条倒序)}`

### `ledger.py` 关键内容

- `CATEGORY_KEYWORDS`：7 类（饮品/餐饮/交通/购物/娱乐/居家/其他），**最长关键词优先**（`categorize`）。
- `LEDGER_LINES`：每类 3 条模板，占位 `{item} {amount} {total}`；`LEDGER_BIG_LINES`（≥200 元追加吐槽）、`LEDGER_PARSE_FAIL`、`LEDGER_EMPTY`、`QUERY_LINES`。
- `normalize_numbers(text)`：中文数字转阿拉伯数字——「奶茶二十二」→「奶茶22」、「打车二十八块」→「打车28块」；只在无阿拉伯数字时启用；`_CN_BAD_ITEMS` 防止把「买了/花了/今天…」后的尾字当中文数字。
- `parse_expense(text)`：第一个数字为金额；剥掉单位（块/元/钱/毛…）、花费动词（花了/消费/付了…）、日期词（今天/昨天…）、记账触发词、标点、句首「买了/吃了/喝了…」；输出 `{"ok":True,"item","category","amount"}`，无金额/金额非法返回 `{"ok":False,"reason"}`。
- `add_entry(item, category, amount, src)`：加锁 → 读 → 追加 → 写 → 返回 `(entry, 今日合计)`。
- `summary()`：今日/本月合计与笔数 + 最近 10 条。
- `_save(entries)`：`tmp.replace(DATA)` 失败（Windows 占用）时原地覆写兜底。
- `ledger_comment()` / `query_comment()` 用 `fill(tpl, vars_)` 填占位。

### `brain.py` 接线

常量：

```python
LEDGER_RECORD_TRIGGERS = ("记账", "记一笔", "记个账", "记一下", "记下来", "记上", "帮我记", "记个", "记下")
LEDGER_MONEY_WORDS = ("元", "块", "钱", "rmb", "¥", "￥", "人民币", "软妹币", "大洋", "毛", "角")
LEDGER_SPEND_WORDS = ("花了", "花掉", "花了我", "消费", "支出", "付了", "用了", "共计", "合计", "一共")
LEDGER_QUERY_PHRASES = ("花了多少", "花多少", "多少花了", "账本", "查账", "记账本", "几笔", "明细", "统计", "消费了多少", "花销")
LEDGER_BLOCK_WORDS = ("多少", "几", "吗", "么", "什么", "怎么", "哪", "？", "?", "几点", "点钟", "点半", "几号",
                      "星期", "礼拜", "生日", "岁", "分钟", "小时", "公里", "温度", "电量", "音量", "歌", "音乐",
                      "灯", "睡", "醒", "提醒", "闹钟", "计时", "倒计时", "天气", "度")
LEDGER_BARE_RE = re.compile(r"^[\u4e00-\u9fffA-Za-z]{1,12}\d+(?:\.\d+)?$")
```

`_ledger_mode(text)` 判定顺序：

1. 含 `LEDGER_QUERY_PHRASES` → `"query"`；或（含 多少/几笔/总共 且含 花/消费/支出/账）→ `"query"`。
2. 含 `LEDGER_RECORD_TRIGGERS` → `"record"`。
3. 含 `LEDGER_BLOCK_WORDS` → `None`（把「明天天气22度」「现在多少度」「几点了」挡掉）。
4. 无数字 → `None`。
5. 含货币词 / 花费词 / 匹配 `LEDGER_BARE_RE` → `"record"`。

> 注意：`LEDGER_BLOCK_WORDS` 里显式放了 `天气/度/温度`，否则「明天天气22度」会被记账抢走；后面加天气功能时两边是配合的。

`process_text` 路由（在 `parse_song` 之后、城市/天气/LLM 之前）：

```python
lmode = _ledger_mode(text)
if lmode == "query":
    return _ledger_query_result(result)
if lmode == "record":
    return _ledger_add_result(result, text, "web" if web else "voice")
```

- `_ledger_query_result`：`result["kind"]="ledger"`、`result["ledger"]={"query":"summary","today_total","today_count","month_total"}`、`add_tts(query_comment 或 LEDGER_EMPTY)`。
- `_ledger_add_result`：`parse_expense` 失败 → 随机 `LEDGER_PARSE_FAIL`；成功 → `add_entry` → `result["ledger"]={"entry","today_total"}` → `add_tts(ledger_comment(...))`。

### ASR 提示词

`ASR_PROMPT` 加入 `"常用记账：记一笔、奶茶22块、午饭花了35、查账。"`，并在 `transcribe_local` 的 junk 元组里加入整段及 `"常用记账"`、`"奶茶22块"`、`"午饭花了35"` 子串。

### 实测例子

| 输入 | 结果 |
|---|---|
| 奶茶 22 | kind=ledger，写入条目「奶茶」饮品 22 元，回复吐槽 + 今日合计 |
| 打车 28 块 / 午饭花了 35 / 帮我记一笔咖啡18 | 对应分类（交通/餐饮/饮品）入库 |
| 奶茶二十二 / 打车二十八块 | 中文数字被转成 22 / 28 |
| 今天花了多少钱 / 账本 / 查账 | kind=ledger query，报今日笔数/合计 + 本月累计；无记录报 `LEDGER_EMPTY` |
| 明天天气22度 / 现在多少度 / 几点了 | 不记账（天气或 LLM 接管） |

用户实测反馈：「完全跑通了！」（含网页 `/control` 路径同样生效）。

---

## 二、A2 天气 + 带伞提醒

### 文件

- `server/weather.py`：Open-Meteo 封装，无 Key。
- `server/settings.py` + `server/settings.json`：`DEFAULTS = {"city": "唐山"}`；`get_all()/get_city()/set_city(city)`；`_save` 同样有 Windows 原地覆写兜底。
- `server/brain.py`：触发词、城市/天气意图、话术、`GET/POST /settings`、`/status` 增加 `city`、`ASR_PROMPT` 增加天气示例。

### `weather.py`

| 符号 | 说明 |
|---|---|
| `GEO_URL` / `FORECAST_URL` | Open-Meteo geocoding / forecast |
| `GEO_TTL = 7天` / `FC_TTL = 30min` | 内存缓存 TTL；缓存在模块级 `_cache`（带 `_lock`），键 `("geo", key)` / `("fc", lat2, lon2)` |
| `WMO_ZH` | 0晴 1晴间多云 2多云 3阴 45/48雾 51/53/55毛毛雨 56/57冻毛毛雨 61/63/65小/中/大雨 66/67冻雨 71/73/75/77雪 80/81/82阵雨 85/86阵雪 95/96/99雷雨冰雹 |
| `SNOW_CODES = {71,73,75,77,85,86}` | 雪判断 |
| `RAIN_CODES = {51..67,80,81,82,95,96,99}` | 雨判断 |
| `geocode(name)` | 返回 `(display_name, lat, lon)` 或 `None`；**key 不以 市/县/区/旗/盟/州 结尾时自动拼「市」**先查，无结果再裸查；按 `(feature_code PPLA/PPLC/PPLG/ADM, 名称精确匹配, population)` 选最优；失败/空结果缓存 `None`（负缓存，防聊天反复等待）；异常返回 `None` |
| `forecast(city, days=3)` | 返回 `(display, raw_json)` 或 `(None, None)`；参数 `daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max`、`current=temperature_2m,apparent_temperature,weather_code`、`timezone=Asia/Shanghai`、`forecast_days=days`；timeout 8s |
| `get_weather(city, day=0)` | 结构化 dict：`city`（如「唐山市」）、`day`、`date`、`desc`、`code`、`tmin`、`tmax`、`rain_prob`、`rain`（下雨码或概率≥40 且非雪）、`snow`、`now_temp`、`now_feels`、`now_desc`；`days=4` 供大后天 |

地理编码实测（2026-12-19，本机直连）：

```
'唐山'  -> ('唐山市', 39.64381, 118.18319)  ~1.0s（首次）
'保定'  -> ('保定市', 38.87288, 115.46246)  ~0.3s
'石家庄'-> ('石家庄市', 38.04139, 114.47861)
'北京'  -> ('北京', 39.9075, 116.39723)
'秦皇岛'-> ('秦皇岛市', 39.94104, 119.58936)
'外面'/'吃饭' -> None（→ 软触发不生效 / 天气回退设置城市）
```

### `brain.py` 天气/城市段

常量与函数：

```python
WEATHER_TRIGGERS = ("天气", "下雨", "有雨", "带伞", "雨伞", "带不带伞", "气温", "温度", "多少度",
                    "几度", "冷不冷", "热不热", "下雪", "刮风", "晴天", "晴吗", "会下")
WEATHER_FAIL_LINES = ["本小姐现在查不到天气，网络好像不太好，等会儿再问我吧。",
                      "天气查询失败了……不是本小姐的问题，是网络不听话。"]
_CITY_SWITCH_RE = re.compile(
    r"(?:切换回|切换到|切回|切到|换回|换到|换成|改回|改成|改为|改到|设成|设为|调成|调到|定位到|定位在|定位|搬到)")
_CITY_CONTEXT_WORDS = ("城市", "地址", "位置", "定位", "天气城市")
CITY_SWITCH_SOFT = ("我现在回到", "我现在在", "我目前在", "我现在回", "我现在", "我回到", "我回",
                    "我在", "我这边是", "这里是", "回到")
CITY_SOFT_STOP = {"吃饭", "看书", "上班", "下班", "家", "家里", "公司", "学校", "外面", "路上", "玩",
                  "忙", "干活", "写作业", "看电视", "听歌", "洗澡", "休息", "干嘛", "做什么", "回家",
                  "等车", "等人", "跑步", "运动", "学习", "工作", "喝水", "发呆", "游戏", "床上",
                  "厕所", "排队", "开车", "坐车", "逛"}
```

- `_clean_city(s)`：去空白/标点 → 去前缀 `改到/改成/改为/换成/换到/换为/换/设成/设为/到/在/为/是/成` → 去句尾 `吧/啦/了/呀/哦/哈/呢/啊` → 必须匹配 `^[\u4e00-\u9fff]{2,8}$`。
- `_city_switch_intent(text)`：先去标点；用 `_CITY_SWITCH_RE` 找**最后一个**切换动词（切回/切换回/切到/换成/换回/改回/改成/改到/设成/定到/调到/搬到…），取其后文本 `_clean_city` 为城市；文本含 `_CITY_CONTEXT_WORDS`（城市/地址/位置/定位）时为显式（校验失败要回「查不到这个地方」），否则为软式（校验失败静默回落聊天，防「换到大杯」误拦）；无切换动词再匹配 `CITY_SWITCH_SOFT` 前缀（我在/我现在在/我回/回到…），city 在 `CITY_SOFT_STOP` 里返回 `None`。例：`把城市切回保定 → (True,'保定')`、`什么 意思？轻轻把城市切回唐山 → (True,'唐山')`、`我在保定 → (False,'保定')`、`我在吃饭 → None`、`帮我换回上一首 → (False,'上一首')`（地理编码失败→回落）、`把奶茶换成咖啡 → (False,'咖啡')`（回落）。
  - **2026-12-19 真实 bug 复盘：** 最初只枚举了「城市改成/把城市换/切换到/定位到/换到」等前缀串，用户说「把城市切回唐山」时 ASR 原文是「把唐市城市切回唐山吧」「什么意思？轻轻把城市切回唐山」，全都错过 → 落到 LLM 回了「办不到」。改成上面的正则 + 上下文判定后，用这两条真实 ASR 文本回放通过。教训：触发词要枚举用户口语的整个近义动词族（改/换/切 × 成/到/为/回/换回/改回…），不要只写一两种说法。
- `_weather_mode(text)`：含 `WEATHER_TRIGGERS` 且不是「冷不冷/热不热」或「你冷…/你热…」开头。
- `_weather_day(compact)`：大后天 3、后天 2、明天 1；含 今天/现在/今日/当前/目前/今儿 → 0；含 带伞/雨伞/带不带伞 → 1；否则 0。
- `_weather_city_from_text(text)`：去标点 → 去 `_WEATHER_PREFIX_RE`（请问/帮我查一下/查查/看看/那…）→ 依次删 `_WEATHER_CLEAN_TOKENS`（日期词、天气词、语气词及「我/你/帮/查/看/问/说/下/会/要/在」等单字）→ 剩余匹配 `^[\u4e00-\u9fff]{2,8}$` 则为候选城市，否则空串。例：`后天保定天气 → 保定`、`唐山今天冷不冷 → 唐山`、`外面下雨了吗 → 外面`（联网查不到自动回退配置城市）。
- `_fmt_temp(v)`：负数「零下N度」，非负「N度」，`None` → `?`。
- `_weather_reply(w, day, want_umbrella=True)`：
  - 主体 `"{今天|明天|后天|大后天}{城市去市}{desc}{，现在X度(仅今天有 now_temp)}，{lo}到{hi}，降水概率{p}%"`；
  - 雪 → `，记得带伞，路上小心滑。`；雨 → `，记得带伞，别被淋成落汤鸡。`；无雨且 `want_umbrella` → `，伞就不用带了。`；否则直接句号结尾。
- `_weather_result(result, text, timing)`：`result["kind"]="weather"`；候选城市失败自动用 `settings.get_city()` 重试一次；仍失败 → `add_tts(random.choice(WEATHER_FAIL_LINES))`；成功填 `result["weather"]={city,day,date,desc,tmin,tmax,rain_prob,rain,snow}` 并 `add_tts(reply)`；`want_umbrella = any(k in compact for k in ("天气","伞","雨","雪","晴"))`。

`process_text` 路由（记账之后、LLM 之前）：

```python
sw = _city_switch_intent(text)
if sw:
    explicit, city = sw
    if city:
        loc = weather.geocode(city)   # 联网验证，失败 None
        if loc:
            saved = settings.set_city(city)
            result["kind"] = "settings"; result["city"] = saved
            add_tts(result, "好，本小姐记住了，以后天气按%s来查，想换随时说。" % saved)
            return result
        if explicit:
            result["kind"] = "settings"
            add_tts(result, "本小姐现在查不到「%s」这个地方，检查下网络或换个城市名再试试。" % city[:10])
            return result

if _weather_mode(text):
    return _weather_result(result, text, timing)
```

### HTTP 接口（给后面的主控网站）

- `GET /settings` → `{"ok":1,"city":"唐山"}`
- `POST /settings`（或 `POST /city`）：body JSON `{"city":"保定"}` 或纯文本 `保定`；先 `_clean_city`，再 `weather.geocode` 校验：
  - 成功 `200 {"ok":1,"city":"保定","resolved":"保定市","settings":{"city":"保定"}}`
  - 缺城市名 `400 {"ok":0,"err":"缺少城市名"}`
  - 查不到 `400 {"ok":0,"err":"没找到这个城市"}`
- `GET /status` 增加 `"city"` 字段。
- 注意：独立网站 F1 做的时候在页面加城市输入框调 `POST /settings`，`/status` 轮询读 `city`；前端不碰任何 Key。

### ASR 提示词

`ASR_PROMPT` 加入 `"常用天气：明天天气怎么样、要带伞吗、城市改成保定。"`；`transcribe_local` junk 元组同步加入整段、`"常用天气"`、`"明天天气怎么样"`、`"要带伞吗"`、`"城市改成保定"`（长片段在前）。

### 实测输出（2026-12-19 本机，默认唐山，随后切保定再切回）

```
明天天气怎么样  -> kind=weather 4.85s(含首次缓存+TTS) 「明天唐山晴，零下8度到1度，降水概率0%，伞就不用带了。」
现在多少度      -> kind=weather 2.09s 「今天唐山阴，现在零下4度，零下7度到0度，降水概率0%。」
要带伞吗        -> kind=weather 0.03s(命中TTS缓存) 「明天唐山晴，零下8度到1度，降水概率0%，伞就不用带了。」
后天保定天气    -> kind=weather 「后天保定晴，零下7度到3度，降水概率0%，伞就不用带了。」(指定城市生效)
城市改成保定    -> kind=settings 「好，本小姐记住了，以后天气按保定来查，想换随时说。」
明天有雨吗      -> kind=weather 「明天保定晴，零下6度到4度，降水概率0%，伞就不用带了。」(已切换)
唐山今天冷不冷  -> kind=weather 「今天唐山阴，现在零下4度，零下7度到0度，降水概率0%。」
我在唐山        -> kind=settings 「好，本小姐记住了，以后天气按唐山来查，想换随时说。」
POST /web/send 明天要带伞吗 -> delivered=True，板子播报
POST /settings {"city":"火星基地"} -> 400 没找到这个城市；{"city":"保定"} -> 200
```

雨/雪话术用假数据单测验证：

```
明天保定中雨，2度到11度，降水概率85%，记得带伞，别被淋成落汤鸡。
今天保定中雨，现在6度，2度到11度，降水概率85%，记得带伞，别被淋成落汤鸡。
明天保定中雪，2度到11度，降水概率70%，记得带伞，路上小心滑。
明天保定晴，2度到11度，降水概率5%，伞就不用带了。
今天保定晴，现在6度，2度到11度，降水概率5%。
```

### 已知注意点

- 「换到下一首」同时命中 `NEXT_TRIGGERS` 和 `CITY_SWITCH_FORCE["换到"]`，因为切歌路由在更前面所以实际先被切歌接走；新增强制短语时检查不被更早路由截胡。
- 软触发「我在<词>」对陌生两字词会查一次地理编码（首次 ~0.3–1s，失败后负缓存）；已配 `CITY_SOFT_STOP` 挡住常见生活词。
- 语音测试时若大脑处于睡眠态，`/text`、`/web/send` 返回 `ignored`：先 `GET /hello` 或说「醒醒」。
- 测试脚本跑完把设置恢复为「唐山」，测试记账条目清理，outbox 用 `GET /hello` 清空。
- 未做：每天早上定时主动播报（归 A4/A3 定时任务）；网站 UI 城市输入框（F1 时接 `POST /settings`）。
