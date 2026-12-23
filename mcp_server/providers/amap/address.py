"""高德地址文本归一与 POI 筛选（纯函数，无网络依赖）。"""
import re
from typing import Dict, List, Optional

# 火车站附属设施关键词（解析车站名时需排除）
STATION_FACILITY_WORDS = (
    "改签", "售票", "检票", "进站", "出站", "入口", "出口", "通道", "停车场",
    "地铁", "公交", "出租", "服务台", "自助", "候车", "卫生间", "厕所",
    "便利店", "餐厅", "商店", "派出所", "警务", "寄存", "广场", "货运", "站前",
)
# 附近车站检索时的过滤词（比车站解析少几个、保持原有筛选口径）
TRAIN_STATION_JUNK_WORDS = (
    "改签", "售票", "检票", "进站", "出站", "入口", "出口", "通道", "停车场",
    "地铁", "公交", "出租", "服务台", "自助", "候车", "卫生间", "厕所",
    "便利店", "餐厅", "商店", "派出所", "警务", "寄存", "广场", "货运", "站前",
)
ADDRESS_GENERIC_WORDS = ("旅游攻略", "游玩攻略", "攻略", "路线", "怎么走", "怎么去",
                         "地址", "位置", "附近", "地方", "这里")
ADDRESS_STOP_WORDS = {"不存在", "这个", "那个", "一个", "什么", "未知"}


def strip_city_suffix(name: str) -> str:
    """去掉城市名末尾的「市」，用于城市名比较与高德 city 参数。"""
    name = (name or "").strip()
    return name[:-1] if name.endswith("市") else name


def as_text(value) -> str:
    """把高德返回的字段归一为字符串。

    直辖市（北京/上海/天津/重庆）的 addressComponent.city 可能返回空列表，
    在此统一归并，避免调用方各自兼容。
    """
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (list, tuple)):
        return "".join(x for x in value if isinstance(x, str)).strip()
    return ""


def is_coord(value: str) -> bool:
    """判断是否为 "经度,纬度" 坐标字符串。"""
    return bool(re.match(r"^\s*-?\d+(?:\.\d+)?\s*,\s*-?\d+(?:\.\d+)?\s*$", str(value or "")))


def address_tokens(address: str) -> set:
    """提取用于真实性比对的关键词（去掉泛化词）。"""
    text = str(address or "")
    for word in ADDRESS_GENERIC_WORDS:
        text = text.replace(word, " ")
    text = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", " ", text)
    tokens = set()
    for chunk in text.split():
        if len(chunk) >= 2 and "不存在" not in chunk:
            tokens.add(chunk)
        # 只按「的」切分，避免把「不存在」切成「不存」
        for part in re.split(r"[的]", chunk):
            if len(part) >= 2 and "不存在" not in part:
                tokens.add(part)
    return {t for t in tokens if t not in ADDRESS_STOP_WORDS}


def address_matches(address: str, *texts: str) -> bool:
    """解析结果是否包含输入关键词，拦截被模糊匹配的无效地址。"""
    joined = " ".join(str(t) for t in texts if t)
    if not joined:
        return False
    tokens = address_tokens(address)
    if not tokens:
        return False
    return any(token in joined for token in tokens)


def pick_poi(address: str, pois: List[Dict], city_hint: Optional[str] = None) -> Optional[Dict]:
    """从 POI 结果中挑选关键词匹配且城市一致的首条。"""
    tokens = address_tokens(address)
    hint = strip_city_suffix(city_hint or "")
    for poi in pois or []:
        if not isinstance(poi, dict):
            continue
        loc = as_text(poi.get("location"))
        if not loc:
            continue
        name = as_text(poi.get("name"))
        addr = as_text(poi.get("address"))
        cityname = strip_city_suffix(as_text(poi.get("cityname")))
        if hint and cityname and hint not in cityname and cityname not in hint:
            continue
        if tokens and not any(tok in name or tok in addr for tok in tokens):
            continue
        return poi
    return None


def pick_station_poi(station_name: str, pois: List[Dict]) -> Optional[Dict]:
    """从 POI 结果中挑出火车站主体，排除进站口、售票厅等附属设施。"""
    core = station_name[:-1] if station_name.endswith("站") else station_name
    candidates = []
    for poi in pois or []:
        if not isinstance(poi, dict):
            continue
        name = as_text(poi.get("name"))
        ptype = as_text(poi.get("type"))
        loc = as_text(poi.get("location"))
        if not name or not loc:
            continue
        if "火车站" not in ptype or "货运" in ptype:
            continue
        if any(w in name for w in STATION_FACILITY_WORDS):
            continue
        if station_name not in name and name not in station_name and core not in name:
            continue
        score = 0 if name == station_name else (1 if name.startswith(station_name) else 2)
        candidates.append((score, poi))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1]
