"""路线规划的纯文本与名称处理（无 IO，便于单测）。"""
import re
from typing import Dict, List

from config.formatting import format_duration

_END_SUFFIXES = (
    "的旅游规划", "旅游规划", "的旅行规划", "旅行规划",
    "的攻略", "攻略", "的游玩攻略", "游玩攻略",
    "的距离", "距离", "的路线", "路线",
    "怎么走", "怎么去", "怎么坐车", "怎么到达",
    "的高铁", "的火车", "的动车", "的高铁票", "的火车票",
    "附近", "周边", "周围", "好玩吗", "怎么样", "推荐",
)
_KNOWN_CITIES = ("北京", "上海", "广州", "深圳", "杭州", "南京", "武汉", "成都")
_STATION_FACILITY_SPLIT = re.compile(
    r"改签|售票|检票|进站|出站|入口|出口|通道|广场|停车场|自助|候车|地铁|公交|出租|服务台"
)


def clean_end_name(end: str) -> str:
    """清洗终点名：去掉口语后缀与末尾「站」。"""
    if not end:
        return end
    end = end.strip()
    for suffix in _END_SUFFIXES:
        if end.endswith(suffix):
            end = end[:-len(suffix)].strip()
    # 12306 站名不含「站」
    if end.endswith("站"):
        end = end[:-1].strip()
    return end


def clean_station_name(name: str) -> str:
    """车站名净化：保留「城市 + 站」，去掉附属设施描述。"""
    if not name:
        return ""
    # 去掉括号内的补充说明
    name = re.sub(r'[（(][^）)]*[）)]', '', str(name))
    name = re.sub(r'[a-zA-Z0-9]', '', name)
    name = re.sub(r'[·•\-\s]+', '', name)
    # 在附属设施关键词处截断
    cut = _STATION_FACILITY_SPLIT.split(name)[0].strip()
    if not cut:
        return ""
    if len(cut) > 8:
        cut = cut[:8]
    if not cut.endswith("站") and len(cut) >= 2:
        cut = cut + "站"
    return cut


def parse_train_duration(duration_str: str) -> int:
    """火车时长字符串 → 分钟数。"""
    try:
        if not duration_str or duration_str == "--":
            return 0
        if ":" in duration_str:
            parts = duration_str.split(":")
            hours = int(parts[0])
            minutes = int(parts[1])
            return hours * 60 + minutes
        return 0
    except (ValueError, IndexError):
        return 0


def format_train_detail(train_info: dict) -> str:
    """火车段详情文本（无实时车次时如实说明）。"""
    if not train_info:
        return (
            "⚠️ 实时车次暂不可用（12306 查询失败）\n"
            "车次 / 发车到达时间 / 票价：暂不可用，请查询铁路 12306 官方\n"
            "下方时长与费用为按距离估算，非实时数据"
        )
    return (
        f"车次: {train_info.get('train_number', '待查询')}\n"
        f"区间: {train_info.get('departure_station', '--')} → {train_info.get('arrival_station', '--')}\n"
        f"时间: {train_info.get('departure_time', '--:--')} → {train_info.get('arrival_time', '--:--')}\n"
        f"历时: {train_info.get('duration', '--')}\n"
        f"二等座余票: {train_info.get('second_class', '--')}"
    )


def build_train_lines(train_info: dict, train_duration_min: int, train_cost: float) -> List[str]:
    """火车段明细行（车次不可用时不编造，明确写出「暂不可用」）。"""
    if train_info:
        return [
            f"  车次: {train_info.get('train_number', '待查询')}",
            f"  区间: {train_info.get('departure_station', '--')} → {train_info.get('arrival_station', '--')}",
            f"  时间: {train_info.get('departure_time', '--:--')} → {train_info.get('arrival_time', '--:--')}",
            f"  历时: {train_info.get('duration', '--')}",
            f"  二等座余票: {train_info.get('second_class', '暂无')}",
            f"  票价: 约 ¥{train_cost:.0f}（按距离估算，非实时）",
        ]
    return [
        "  ⚠️ 实时车次暂不可用（12306 查询失败），以下为估算数据",
        "  车次: 暂不可用，请查询铁路 12306 官方",
        "  时间: 暂不可用",
        f"  历时: {format_duration(train_duration_min)}（按距离估算，非实时）",
        f"  票价: 约 ¥{train_cost:.0f}（按距离估算，非实时）",
    ]


def estimate_train_duration(distance_km: float) -> int:
    """按距离估算火车段耗时：约 250km/h，另加 40 分钟缓冲，下限 60 分钟。"""
    try:
        if distance_km <= 0:
            return 0
        return max(60, int(distance_km / 250.0 * 60 + 40))
    except Exception:
        return 0


def extract_city_from_address(address: str) -> str:
    """从地址文本中提取城市名，未命中时取前两字兜底。"""
    for city in _KNOWN_CITIES:
        if city in address:
            return city
    return address[:2] if len(address) >= 2 else address


def parse_transit_segments(segments: List[Dict], start: str, end: str) -> List[str]:
    """解析高德公交 / 地铁换乘明细。

    每个 segment 可能同时含 walking / bus / railway / taxi，需逐项解析。
    """
    details = [
        f"公共交通：{start} → {end}",
        "换乘明细：",
    ]
    step = 1
    for segment in segments:
        if not isinstance(segment, dict):
            continue

        walking = segment.get("walking")
        if isinstance(walking, list):
            walking = walking[0] if walking else {}
        if isinstance(walking, dict):
            w_dist = float(walking.get("distance") or 0)
            w_dur = int(float(walking.get("duration") or 0) / 60) if walking.get("duration") else 0
            if w_dist > 0:
                details.append(f"  {step}. 步行约 {w_dist:.0f}m（约 {w_dur} 分钟）")
                step += 1

        bus = segment.get("bus")
        if isinstance(bus, list):
            bus = bus[0] if bus else {}
        buslines = bus.get("buslines", []) if isinstance(bus, dict) else []
        buslines = [b for b in buslines if isinstance(b, dict)]
        if buslines:
            busline = buslines[0]
            name = busline.get("name") or "公交/地铁"
            dep_stop = busline.get("departure_stop") or {}
            arr_stop = busline.get("arrival_stop") or {}
            dep = dep_stop.get("name", "") if isinstance(dep_stop, dict) else ""
            arr = arr_stop.get("name", "") if isinstance(arr_stop, dict) else ""
            dur = int(float(busline.get("duration") or 0) / 60) if busline.get("duration") else 0
            dist = float(busline.get("distance") or 0)
            seg_text = f"  {step}. 乘坐 {name}"
            if dep or arr:
                seg_text += f"：{dep} → {arr}"
            seg_text += f"（约 {dur} 分钟 / {dist / 1000:.1f}km）"
            details.append(seg_text)
            step += 1
            for alt in buslines[1:3]:
                alt_name = alt.get("name")
                if alt_name:
                    details.append(f"     备选线路：{alt_name}")

        railway = segment.get("railway")
        if isinstance(railway, dict) and railway.get("name"):
            details.append(f"  {step}. 乘坐 {railway.get('name')}")
            step += 1

        taxi = segment.get("taxi")
        if isinstance(taxi, dict) and taxi.get("distance"):
            t_dist = float(taxi.get("distance") or 0)
            t_dur = int(float(taxi.get("duration") or 0) / 60) if taxi.get("duration") else 0
            details.append(f"  {step}. 打车约 {t_dist / 1000:.1f}km（约 {t_dur} 分钟）")
            step += 1

    if step == 1:
        details.append("  （未解析到可用的公交换乘明细）")
    return details
