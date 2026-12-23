"""火车路线规划：市中心 → 起点站 → 终点站 → 市中心，含 12306 车次查询与兜底估算。"""
import logging
import traceback
from typing import TYPE_CHECKING

from config.formatting import format_duration, format_cost
from mcp_server.services.route_utils import estimate_train_cost, straight_distance_km
from mcp_server.services.route_planner import text as route_text
from mcp_server.services.route_planner.models import RoutePlanningResult

if TYPE_CHECKING:
    from mcp_server.services.route_planner.planner import RoutePlanner

logger = logging.getLogger(__name__)

# 城市 → 主火车站（带「站」用于 POI 解析，查询 12306 前再去掉）
CITY_STATION_MAP = {
    "北京": "北京南站", "上海": "上海虹桥站",
    "天津": "天津站", "重庆": "重庆北站",
    "广州": "广州南站", "深圳": "深圳北站",
    "杭州": "杭州东站", "南京": "南京南站",
    "武汉": "武汉站", "成都": "成都东站",
    "西安": "西安北站", "济南": "济南西站",
    "长沙": "长沙南站", "郑州": "郑州东站",
    "沈阳": "沈阳北站", "大连": "大连站",
    "青岛": "青岛站", "厦门": "厦门站",
    "苏州": "苏州站", "宁波": "宁波站",
}


async def _resolve_start_station(planner: "RoutePlanner", start: str, has_start: bool,
                                 real_start_loc: str):
    """确定起点站名与站体坐标：映射表命中则解析站体，否则搜索附近车站。"""
    if has_start and start in CITY_STATION_MAP:
        train_station_from = CITY_STATION_MAP[start]
        station_loc = await planner.amap.resolve_station(train_station_from, city_hint=start)
        logger.info(f"🏙️ 起点城市映射: {start} -> {train_station_from} ({station_loc})")
        return train_station_from, station_loc

    start_stations = await planner.amap.find_train_stations(real_start_loc, radius=80000)
    if start_stations:
        nearest_station = start_stations[0]
        raw_name = nearest_station.get("name", "")
        train_station_from = planner._clean_station_name(raw_name)
        station_loc = nearest_station.get("location", real_start_loc)
        logger.info(f"🚉 附近车站: {raw_name} -> 净化后: {train_station_from} ({station_loc})")
        return train_station_from, station_loc

    # 未找到车站则用城市名兜底
    train_station_from = start if has_start else "未知站点"
    logger.warning(f"⚠️ 未找到附近车站，使用: {train_station_from}")
    return train_station_from, real_start_loc


async def _driving_leg(planner: "RoutePlanner", origin: str, destination: str,
                       fallback_dist: float, fallback_dur: float, label: str):
    """单段市内驾车距离（km）与时长（min），失败时使用兜底值。"""
    if not origin or not destination:
        return fallback_dist, fallback_dur
    route = await planner.amap.driving_route(origin, destination)
    if route and route.get("status") == "1":
        path = route["route"]["paths"][0]
        dist = float(path.get("distance", 0)) / 1000
        dur = float(path.get("duration", 0)) / 60
        logger.info(f"🚗 {label}: {dist:.1f}km, {dur:.0f}min")
        return dist, dur
    return fallback_dist, fallback_dur


async def _query_train_or_estimate(planner: "RoutePlanner", result: RoutePlanningResult,
                                   date: str, station_from: str, station_to: str,
                                   start_loc: str, end_loc: str) -> float:
    """查询 12306 车次并填充结果；返回火车票价（实时缺失时按距离估算）。"""
    train_info = await planner._get_train_schedule(date, station_from, station_to)
    if train_info and train_info.get("success") and train_info.get("trains"):
        result.train_info = train_info["trains"][0]
        # 车次与余票为实时数据；票价无接口，按距离估算，故标记 partial
        result.data_quality = "partial"
        result.is_realtime = False
        result.warnings.append("车次/余票为 12306 实时数据，票价为按距离估算（12306 余票接口不返回票价）")
        logger.info(f"🚄 查询到 {len(train_info['trains'])} 趟列车")
        return estimate_train_cost(start_loc, end_loc)

    # 查不到车次时不编造，仅保留距离估算并标记 estimated
    result.train_info = None
    result.data_quality = "estimated"
    result.is_realtime = False
    result.warnings.append(
        "未获取到 12306 实时车次：车次、发车/到达时间、票价均不可用，请以 12306 官方为准"
    )
    result.warnings.append("火车段时长与费用为按距离估算，非实时数据")
    logger.warning("⚠️ 未查询到火车信息，结果标记 estimated（不再填充假车次）")
    return estimate_train_cost(start_loc, end_loc)


async def plan_train_route(planner: "RoutePlanner", start: str, end: str, start_loc: str,
                           end_loc: str, date: str, user_real_location: str = None) -> RoutePlanningResult:
    """规划火车路线；无起点时用定位坐标替代市中心，并选择附近车站。"""
    result = RoutePlanningResult()
    result.transport_mode = "Train Travel"

    try:
        if not start_loc or not end_loc:
            result.error = "无法解析起点或终点地址，无法规划火车路线"
            result.data_quality = "failed"
            result.is_realtime = False
            return result

        # 1. 起点与坐标
        has_start = bool(start and start.strip() and start != "当前定位")
        if has_start:
            segment1_from = start  # 展示名
            real_start_loc = start_loc  # 城市中心坐标
            logger.info(f"📍 有起点城市: {start}, 城市中心坐标: {real_start_loc}")
        elif user_real_location and user_real_location.strip():
            # 无起点但有 GPS
            segment1_from = "当前定位"
            real_start_loc = user_real_location
            logger.info(f"📍 无起点，使用GPS坐标: {real_start_loc}")
        else:
            segment1_from = "当前定位"
            real_start_loc = start_loc
            logger.info(f"📍 无起点，使用默认坐标: {real_start_loc}")

        # 2. 起点站
        train_station_from, start_station_location = await _resolve_start_station(
            planner, start, has_start, real_start_loc
        )

        # 3. 终点站
        end_clean = planner._clean_end_name(end)
        if end_clean in CITY_STATION_MAP:
            train_station_to = CITY_STATION_MAP[end_clean]
            logger.info(f"🏙️ 终点城市映射: {end_clean} -> {train_station_to}")
        else:
            train_station_to = planner._clean_station_name(end_clean)
            logger.info(f"🚉 终点车站: {train_station_to}")
        end_station_loc = await planner.amap.resolve_station(train_station_to, city_hint=end_clean)

        # 4. 三段距离与时长
        seg1_dist, seg1_dur = await _driving_leg(
            planner, real_start_loc, start_station_location, 0.0, 0.0, "第1段"
        )
        city_distance = straight_distance_km(start_loc, end_loc)
        seg3_dist, seg3_dur = await _driving_leg(
            planner, end_station_loc, end_loc, 15.0, 30.0, "第3段"
        )

        # 5. 查询 12306 车次
        train_cost = await _query_train_or_estimate(
            planner, result, date, train_station_from, train_station_to,
            start_station_location, end_loc,
        )

        # 6. 汇总费用、距离与时长
        train_duration_min = (
            planner._parse_train_duration(result.train_info.get("duration", "0"))
            if result.train_info else 0
        )
        if train_duration_min <= 0:
            # 时长无法解析或无实时车次时，按距离估算并标注
            train_duration_min = planner._estimate_train_duration(city_distance)
            result.warnings.append(
                f"火车段按 {city_distance:.0f}km / 高铁约 250km·h⁻¹ 估算约 {train_duration_min} 分钟"
            )

        result.total_cost = train_cost + max(20, seg1_dist * 0.8) + max(20, seg3_dist * 0.8)
        result.total_distance = city_distance
        result.total_duration = int(seg1_dur + train_duration_min + seg3_dur)
        if not result.is_realtime:
            result.warnings.append("总耗时/总费用包含估算成分，仅供出行参考")

        # 7. 组装三段结果
        result.segment_1 = {
            "step": 1,
            "icon": "🚗",
            "mode": "市内交通",
            "from": segment1_from,
            "to": train_station_from,
            "distance": seg1_dist,
            "duration": int(seg1_dur),
            "detail": f"从 {segment1_from} 驾车前往 {train_station_from}，约 {seg1_dist:.1f}km，{int(seg1_dur)}分钟"
        }
        result.segment_2 = {
            "step": 2,
            "icon": "🚄",
            "mode": "高铁",
            "from": train_station_from,
            "to": train_station_to,
            "distance": city_distance,
            "duration": train_duration_min,
            "detail": planner._format_train_detail(result.train_info)
        }
        result.segment_3 = {
            "step": 3,
            "icon": "🚗",
            "mode": "市内交通",
            "from": train_station_to,
            "to": end_clean,
            "distance": seg3_dist,
            "duration": int(seg3_dur),
            "detail": f"从 {train_station_to} 驾车前往 {end_clean}市中心，约 {seg3_dist:.1f}km，{int(seg3_dur)}分钟"
        }

        # 8. route_details 文本
        train_lines = route_text.build_train_lines(result.train_info, train_duration_min, train_cost)
        result.route_details = [
            "📍 第1段：市内交通",
            f"  从 {segment1_from} 到 {train_station_from}",
            f"  距离: {seg1_dist:.1f}km",
            f"  用时: {int(seg1_dur)}分钟",
            "",
            "🚄 第2段：火车",
            f"  从 {train_station_from} → {train_station_to}",
            *train_lines,
            "",
            "📍 第3段：市内交通",
            f"  从 {train_station_to} 到 {end_clean}市中心",
            f"  距离: {seg3_dist:.1f}km",
            f"  用时: {int(seg3_dur)}分钟",
            "",
            "📊 总览",
            f"  总距离: {city_distance:.1f}km",
            f"  总耗时: {format_duration(result.total_duration)}",
            f"  总费用: {format_cost(result.total_cost)}",
            f"  数据质量: {result.data_quality}{'（含估算，非实时）' if not result.is_realtime else '（实时）'}",
            *(f"  ⚠️ {w}" for w in result.warnings),
        ]

        logger.info("✅ 火车路线规划完成")
        return result

    except Exception as e:
        result.error = f"规划失败：{str(e)}"
        logger.error(f"_plan_train_route 异常: {e}")
        logger.error(traceback.format_exc())
        return result
