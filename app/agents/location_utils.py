"""起终点解析公共工具：口语清洗、地名过滤、GPS 坐标解析与逆地理编码。"""
from typing import Optional, Tuple

from config.logging import get_logger

logger = get_logger(__name__)

# 地名合法性校验：只排除查询词与商业 POI 后缀，其余交给地理编码判断
_QUERY_WORDS = (
    "好玩", "景点", "美食", "推荐", "攻略", "怎么", "多少", "天气",
    "多少钱", "几天", "安排", "路线", "哪里", "哪些", "附近",
)
_POI_SUFFIXES = (
    "体验店", "生活馆", "便利店", "旗舰店", "专卖店", "连锁店",
    "小区", "大厦", "商场", "写字楼", "超市", "咖啡厅", "餐厅", "饭店",
)
_PLACE_PREFIXES = ("从", "到", "去", "往")


def strip_place_prefix(name: str) -> str:
    """去掉口语前缀（从 / 到 / 去 / 往）。"""
    text = (name or "").strip()
    for prefix in _PLACE_PREFIXES:
        if text.startswith(prefix):
            text = text[len(prefix):].strip()
    return text


def looks_like_place(name: str) -> bool:
    """判断抽取结果是否像可用于地理编码的地名。"""
    if not name:
        return False
    text = name.strip()
    if not 2 <= len(text) <= 12:
        return False
    if any(w in text for w in _QUERY_WORDS):
        return False
    if text.endswith(_POI_SUFFIXES):
        return False
    return True


def parse_origin_destination(user_input: str) -> Tuple[str, str]:
    """按「到」拆分起终点，并清理口语后缀与前缀；不校验地名合法性。"""
    text = (user_input or "").strip()
    for suffix in ("的路线", "怎么坐车", "怎么到达", "怎么去", "怎么走"):
        if text.endswith(suffix):
            text = text[:-len(suffix)].strip()
    text = strip_place_prefix(text)
    if "到" in text:
        origin, destination = text.split("到", 1)
        return origin.strip(), destination.strip()
    return "", text


def parse_gps_coords(gps_coords: Optional[str]) -> Optional[Tuple[float, float]]:
    """解析 "lat,lng" → (lat, lng)；缺失或格式非法返回 None。"""
    if not gps_coords:
        return None
    parts = str(gps_coords).split(",")
    if len(parts) != 2:
        return None
    try:
        return float(parts[0].strip()), float(parts[1].strip())
    except ValueError:
        return None


async def resolve_gps_area(mcp_adapter, gps_coords: Optional[str]) -> Tuple[str, str]:
    """GPS 坐标经 MCP 逆地理编码 → (city, district)；失败返回 ("", "")。"""
    coords = parse_gps_coords(gps_coords)
    if not coords:
        return "", ""
    lat, lng = coords
    try:
        loc = await mcp_adapter.call_tool_json(
            "reverse_geocode", {"location": f"{lng},{lat}"}
        )
    except Exception as e:
        logger.warning(f"GPS 逆地理编码失败: {e}")
        return "", ""
    if loc.get("status") != "success":
        return "", ""
    return loc.get("city") or "", loc.get("district") or ""
