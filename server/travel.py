# -*- coding: utf-8 -*-
"""Region query + offline travel recommendation tied to the remembered city."""
import random
import re

_PUNCT_RE = re.compile(r"[\s，。！？!?、,.]+")

REGION_BLOCK = ("见过", "说过", "听过", "看到", "认得", "认识", "遇到", "买到", "吃到")
REGION_KEYS = (
    "我在哪个地区", "我在什么地区", "我是什么地区", "我是哪个地区", "我属于哪个地区",
    "我在哪个城市", "我在什么城市", "我是什么城市", "我是哪个城市", "我在哪个省", "我是哪个省的",
    "我现在在哪个", "我现在在哪", "我现在在什么", "我现在在哪里", "我现在在哪儿",
    "我在哪里", "我在哪儿", "我在哪个地方", "我在什么地方", "我在哪",
    "我所在地区", "我所在的城市", "我所在的地区", "我所在位置", "我所在的",
    "我现在的地区", "我现在的位置", "我现在所在", "我目前在哪个", "我目前在哪儿",
    "我目前在哪里", "我这边是哪里", "我这边是哪儿", "我这边是哪个",
)

TRAVEL_BLOCK = ("你去哪", "你在哪", "你打算去哪", "你想去哪")
TRAVEL_KEYS = (
    "想去旅游", "想旅游", "去旅游", "出去旅游", "旅游推荐", "推荐旅游", "推荐个旅游",
    "旅游去哪", "去哪旅游", "去哪里旅游", "去哪儿旅游", "去哪玩", "去哪里玩", "去哪儿玩",
    "去哪转转", "去哪逛逛", "去哪度假", "去哪里度假", "去哪度假", "去哪散心",
    "好玩的地方", "推荐个好玩", "推荐点好玩", "想出去玩", "想出去走走", "出去玩",
    "周边游", "自驾游", "周末去哪", "放假去哪", "假期去哪", "带我去玩", "出去逛逛",
)

PREF_WORDS = (
    ("sea", ("看海", "海边", "大海", "海岛", "海滩", "海景", "潜水", "沙滩")),
    ("mountain", ("爬山", "登山", "山水", "山里", "雪山")),
    ("ancient", ("古镇", "古城", "古都", "历史", "古迹", "文化", "古城墙")),
    ("food", ("美食", "小吃", "吃货", "好吃的", "吃")),
    ("snow", ("滑雪", "冰雪", "看雪", "玩雪", "雪")),
    ("warm", ("避寒", "暖和", "温暖", "怕冷", "过冬")),
    ("quiet", ("安静", "清净", "放松", "发呆", "慢节奏", "躺平", "散心")),
    ("city", ("逛街", "购物", "城市", "乐园", "游乐园", "热闹")),
)

AREA_BY_CITY = {
    # 京津冀
    "北京": "京津冀", "天津": "京津冀", "唐山": "京津冀", "保定": "京津冀", "石家庄": "京津冀",
    "秦皇岛": "京津冀", "张家口": "京津冀", "承德": "京津冀", "廊坊": "京津冀", "沧州": "京津冀",
    "邯郸": "京津冀", "邢台": "京津冀", "衡水": "京津冀", "定州": "京津冀", "涿州": "京津冀",
    "雄安": "京津冀", "白洋淀": "京津冀",
    # 东北
    "沈阳": "东北", "大连": "东北", "长春": "东北", "吉林": "东北", "哈尔滨": "东北",
    "齐齐哈尔": "东北", "牡丹江": "东北", "延吉": "东北", "长白山": "东北", "鞍山": "东北",
    "抚顺": "东北", "锦州": "东北", "大庆": "东北", "伊春": "东北",
    # 华东
    "上海": "华东", "杭州": "华东", "苏州": "华东", "南京": "华东", "无锡": "华东",
    "宁波": "华东", "温州": "华东", "绍兴": "华东", "嘉兴": "华东", "湖州": "华东",
    "合肥": "华东", "黄山": "华东", "芜湖": "华东", "厦门": "华东", "福州": "华东",
    "泉州": "华东", "青岛": "华东", "济南": "华东", "烟台": "华东", "威海": "华东",
    "潍坊": "华东", "日照": "华东", "南昌": "华东", "景德镇": "华东", "九江": "华东",
    "婺源": "华东", "乌镇": "华东", "周庄": "华东", "泰安": "华东", "曲阜": "华东",
    # 华南
    "广州": "华南", "深圳": "华南", "珠海": "华南", "佛山": "华南", "东莞": "华南",
    "惠州": "华南", "汕头": "华南", "湛江": "华南", "南宁": "华南", "桂林": "华南",
    "阳朔": "华南", "柳州": "华南", "北海": "华南", "海口": "华南", "三亚": "华南",
    "琼海": "华南", "万宁": "华南", "陵水": "华南",
    # 华中
    "武汉": "华中", "长沙": "华中", "张家界": "华中", "岳阳": "华中", "洛阳": "华中",
    "郑州": "华中", "开封": "华中", "安阳": "华中", "南阳": "华中", "宜昌": "华中",
    "襄阳": "华中", "恩施": "华中", "神农架": "华中", "十堰": "华中",
    # 西南
    "成都": "西南", "重庆": "西南", "绵阳": "西南", "乐山": "西南", "峨眉山": "西南",
    "九寨沟": "西南", "稻城": "西南", "昆明": "西南", "大理": "西南", "丽江": "西南",
    "香格里拉": "西南", "西双版纳": "西南", "贵阳": "西南", "遵义": "西南", "安顺": "西南",
    "拉萨": "西南", "林芝": "西南", "日喀则": "西南",
    # 西北
    "西安": "西北", "咸阳": "西北", "宝鸡": "西北", "延安": "西北", "汉中": "西北",
    "兰州": "西北", "敦煌": "西北", "张掖": "西北", "嘉峪关": "西北", "西宁": "西北",
    "青海湖": "西北", "银川": "西北", "中卫": "西北", "乌鲁木齐": "西北", "喀什": "西北",
    "伊犁": "西北", "阿勒泰": "西北", "吐鲁番": "西北",
    # 内蒙古
    "呼和浩特": "内蒙古", "包头": "内蒙古", "鄂尔多斯": "内蒙古", "呼伦贝尔": "内蒙古",
    "赤峰": "内蒙古", "乌兰察布": "内蒙古", "锡林郭勒": "内蒙古",
}

ALL_YEAR = ()
AREAS = {
    "京津冀": [
        {"name": "北京", "why": "逛故宫胡同，城里吃住方便", "tags": ("ancient", "city", "food")},
        {"name": "天津", "why": "五大道听相声，小吃管够", "tags": ("city", "food", "ancient")},
        {"name": "张家口崇礼", "why": "冬奥雪场，冬天滑雪正合适", "tags": ("snow", "mountain"),
         "seasons": ("winter",)},
        {"name": "秦皇岛北戴河", "why": "看海吃海鲜，夏天最舒服", "tags": ("sea", "food"),
         "seasons": ("summer",)},
        {"name": "承德避暑山庄", "why": "皇家园林加草原，夏天避暑", "tags": ("ancient", "mountain", "quiet"),
         "seasons": ("summer",)},
        {"name": "保定白石山", "why": "太行峡谷栈道，周末爬山刚好", "tags": ("mountain",),
         "seasons": ("spring", "summer", "autumn")},
    ],
    "东北": [
        {"name": "哈尔滨", "why": "冰雪大世界加中央大街，冬天最带劲", "tags": ("snow", "city"),
         "seasons": ("winter",)},
        {"name": "长春", "why": "净月潭和伪满皇宫，冬看雪夏避暑", "tags": ("snow", "ancient"),
         "seasons": ("winter", "summer", "spring")},
        {"name": "沈阳", "why": "故宫加西塔美食，东北烟火气足", "tags": ("ancient", "food", "city")},
        {"name": "大连", "why": "海边城市，夏天看海吃海鲜惬意", "tags": ("sea", "food", "city"),
         "seasons": ("spring", "summer", "autumn")},
        {"name": "长白山", "why": "天池雪岭，冬天滑雪夏天避暑", "tags": ("mountain", "snow"),
         "seasons": ("winter", "summer")},
        {"name": "延吉", "why": "朝鲜族美食小城，吃逛很放松", "tags": ("food", "quiet")},
    ],
    "华东": [
        {"name": "杭州", "why": "西湖慢慢走，春秋最出片", "tags": ("quiet", "ancient"),
         "seasons": ("spring", "autumn")},
        {"name": "苏州", "why": "园林加平江路，逛吃很雅致", "tags": ("ancient", "quiet", "food")},
        {"name": "上海", "why": "外滩陆家嘴，逛街吃喝选择多", "tags": ("city", "food")},
        {"name": "南京", "why": "梧桐大道夫子庙，秋天最有味道", "tags": ("ancient", "food"),
         "seasons": ("spring", "autumn")},
        {"name": "厦门", "why": "鼓浪屿看海喝咖啡，冬天也不冷", "tags": ("sea", "warm", "quiet"),
         "seasons": ("winter", "spring", "autumn")},
        {"name": "黄山", "why": "奇松云海，爬山看日出", "tags": ("mountain",)},
        {"name": "乌镇", "why": "江南水乡古镇，慢慢逛很舒服", "tags": ("ancient", "quiet")},
        {"name": "青岛", "why": "红瓦绿树啤酒海鲜，夏天看海最爽", "tags": ("sea", "food", "city"),
         "seasons": ("spring", "summer", "autumn")},
        {"name": "泉州", "why": "古城古厝加小吃，冬天逛着舒服", "tags": ("ancient", "food", "warm"),
         "seasons": ("winter", "spring", "autumn")},
    ],
    "华南": [
        {"name": "三亚", "why": "冬天避寒看海首选，阳光沙滩管够", "tags": ("sea", "warm"),
         "seasons": ("winter",)},
        {"name": "海口", "why": "骑楼老街加海边，暖和又慢节奏", "tags": ("sea", "food", "warm", "quiet"),
         "seasons": ("winter", "spring")},
        {"name": "广州", "why": "早茶加骑楼，城市逛吃两不误", "tags": ("food", "city", "ancient")},
        {"name": "深圳", "why": "海滨公园加商圈，周末轻松逛", "tags": ("city", "sea")},
        {"name": "桂林阳朔", "why": "漓江山水，春秋最美", "tags": ("mountain", "quiet"),
         "seasons": ("spring", "summer", "autumn")},
        {"name": "北海涠洲岛", "why": "海岛看海吃海鲜，冬天也暖和", "tags": ("sea", "warm", "food"),
         "seasons": ("winter", "spring", "autumn")},
        {"name": "珠海", "why": "海岛加长隆，带娃或放松都合适", "tags": ("city", "sea", "quiet")},
    ],
    "华中": [
        {"name": "武汉", "why": "东湖樱花黄鹤楼，春天热干面走起", "tags": ("food", "ancient", "city"),
         "seasons": ("spring", "autumn")},
        {"name": "长沙", "why": "橘子洲加满街小吃，夜生活丰富", "tags": ("food", "city")},
        {"name": "张家界", "why": "奇峰玻璃桥，爬山看云雾", "tags": ("mountain",)},
        {"name": "洛阳", "why": "龙门石窟加水席，春天牡丹最盛", "tags": ("ancient", "food"),
         "seasons": ("spring", "autumn")},
        {"name": "开封", "why": "清明上河园，古都逛吃很惬意", "tags": ("ancient", "food", "city")},
    ],
    "西南": [
        {"name": "成都", "why": "火锅熊猫加茶馆，慢生活巴适", "tags": ("food", "quiet", "city")},
        {"name": "重庆", "why": "山城夜景加火锅，烟火气拉满", "tags": ("food", "city")},
        {"name": "九寨沟", "why": "彩林碧水，秋天最美", "tags": ("mountain", "quiet"),
         "seasons": ("autumn",)},
        {"name": "大理", "why": "洱海骑行古城发呆，冬天也舒服", "tags": ("sea", "warm", "quiet"),
         "seasons": ("winter", "spring", "autumn")},
        {"name": "丽江", "why": "古城雪山，慢慢逛很放松", "tags": ("ancient", "mountain", "quiet"),
         "seasons": ("winter", "spring", "autumn")},
        {"name": "西双版纳", "why": "雨林加夜市，冬天避寒首选", "tags": ("warm", "quiet", "food"),
         "seasons": ("winter", "spring")},
        {"name": "贵阳", "why": "黄果树加酸汤鱼，夏天避暑", "tags": ("mountain", "food"),
         "seasons": ("summer",)},
        {"name": "拉萨", "why": "布达拉宫加雪山蓝天，夏秋最舒服", "tags": ("mountain", "ancient"),
         "seasons": ("summer", "autumn")},
    ],
    "西北": [
        {"name": "西安", "why": "兵马俑大唐不夜城，肉夹馍泡馍管够", "tags": ("ancient", "food", "city"),
         "seasons": ("spring", "autumn")},
        {"name": "敦煌", "why": "莫高窟鸣沙山，春秋去最舒服", "tags": ("ancient", "mountain"),
         "seasons": ("spring", "autumn")},
        {"name": "青海湖", "why": "环湖看油菜花，夏天最美", "tags": ("quiet", "mountain"),
         "seasons": ("summer",)},
        {"name": "兰州", "why": "黄河边一碗牛肉面，实在又好吃", "tags": ("food", "city")},
        {"name": "喀纳斯", "why": "秋色一绝，夏天草原也舒服", "tags": ("mountain", "quiet"),
         "seasons": ("summer", "autumn")},
        {"name": "银川", "why": "沙湖西夏王陵，西北风情足", "tags": ("ancient",),
         "seasons": ("spring", "summer", "autumn")},
    ],
    "内蒙古": [
        {"name": "呼伦贝尔", "why": "大草原骑马，夏天最舒服", "tags": ("quiet",),
         "seasons": ("summer",)},
        {"name": "呼和浩特", "why": "烧麦加草原周边，短途放松", "tags": ("food",)},
        {"name": "鄂尔多斯", "why": "响沙湾玩沙加草原，夏秋都行", "tags": ("quiet",),
         "seasons": ("summer", "autumn")},
    ],
}

AREA_HINTS = ("华北", "京津冀", "东北", "华东", "江南", "华南", "华中", "西南", "西北", "内蒙古")


def _compact(text):
    return _PUNCT_RE.sub("", text or "")


def parse_region_query(text):
    """True when the user asks where he/she is currently located."""
    c = _compact(text)
    if not c or any(k in c for k in REGION_BLOCK):
        return False
    return any(k in c for k in REGION_KEYS)


def region_reply(city):
    c = str(city or "").strip().rstrip("市") or "唐山"
    return "你现在在%s，本小姐记着呢。" % c


def parse_travel(text):
    """True when the user asks for travel / outing recommendations."""
    c = _compact(text)
    if not c or any(k in c for k in TRAVEL_BLOCK):
        return False
    if any(k in c for k in TRAVEL_KEYS):
        return True
    if "旅游" in c and any(k in c for k in ("推荐", "去哪", "哪里", "想去", "好玩", "计划", "打算", "地方")):
        return True
    return False


def parse_prefs(text):
    c = _compact(text)
    prefs = []
    for tag, words in PREF_WORDS:
        if any(w.strip() in c for w in words):
            prefs.append(tag)
    return prefs


def season_of(month):
    if month in (12, 1, 2):
        return "winter"
    if month in (3, 4, 5):
        return "spring"
    if month in (6, 7, 8):
        return "summer"
    return "autumn"


def area_of(city):
    c = str(city or "").strip()
    c = re.sub(r"市$", "", c)
    if c in AREA_BY_CITY:
        return AREA_BY_CITY[c]
    for name, area in AREA_BY_CITY.items():
        if name and name in c:
            return area
    return ""


def recommend(origin, month=None, text="", rng=None):
    """Recommend spots near origin for the current season, honoring prefs in text."""
    if month is None:
        import datetime as _dt
        month = _dt.datetime.now().month
    rng = rng or random
    origin_city = str(origin or "").strip().rstrip("市") or "唐山"
    area = area_of(origin_city)
    season = season_of(month)
    prefs = parse_prefs(text)
    pool = list(AREAS.get(area) or [s for lst in AREAS.values() for s in lst])
    in_season, out_season = [], []
    for s in pool:
        seasons = s.get("seasons")
        if seasons and season not in seasons:
            out_season.append(s)
        else:
            in_season.append(s)
    cands = in_season or out_season
    scored = []
    for i, s in enumerate(cands):
        score = 0
        if s.get("seasons"):
            score += 2
        for tag in prefs:
            if tag in s.get("tags", ()):
                score += 5
        scored.append((score, i, s))
    scored.sort(key=lambda x: (-x[0], x[1]))
    top = [x for x in scored if x[0] == scored[0][0]]
    first = rng.choice(top)[2]
    rest = [x for x in scored if x[2]["name"] != first["name"]]
    if rest:
        best_rest = rest[0][0]
        second_pool = [x[2] for x in rest if x[0] == best_rest]
        second = rng.choice(second_pool)
    else:
        second = None
    if second:
        reply = "%s的话，%d月本小姐推荐去%s，%s；备选%s，%s。" % (
            origin_city, month, first["name"], first["why"], second["name"], second["why"])
    else:
        reply = "%s的话，%d月本小姐推荐去%s，%s。" % (
            origin_city, month, first["name"], first["why"])
    return {
        "origin": origin_city,
        "area": area or "通用",
        "season": season,
        "month": month,
        "prefs": prefs,
        "spots": [{"name": s["name"], "why": s["why"], "tags": list(s.get("tags", ()))} for s in
                  ([first] + ([second] if second else []))],
        "reply": reply,
    }
