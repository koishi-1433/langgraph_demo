"""路线规划工具：参数校验、调用 RoutePlanner 并封装数据质量元信息。"""
import asyncio
import math
from datetime import datetime
from typing import Any

from mcp_server.instance import mcp
from config.settings import settings
from config.logging import get_logger

logger = get_logger(__name__)


def _calculate_straight_distance(start_loc: str, end_loc: str) -> float:
    """两点（"lng,lat"）间的球面直线距离（公里）。"""
    try:
        start_lng, start_lat = map(float, start_loc.split(','))
        end_lng, end_lat = map(float, end_loc.split(','))
        start_lat_rad = math.radians(start_lat)
        end_lat_rad = math.radians(end_lat)
        delta_lat = math.radians(end_lat - start_lat)
        delta_lng = math.radians(end_lng - start_lng)
        a = (math.sin(delta_lat / 2) ** 2 +
             math.cos(start_lat_rad) * math.cos(end_lat_rad) * math.sin(delta_lng / 2) ** 2)
        c = 2 * math.asin(math.sqrt(a))
        return 6371.0 * c
    except Exception as e:
        logger.error(f"直线距离计算失败: {e}")
        return 0.0


@mcp.tool()
def route_planning(origin: str, destination: str, mode: str = "auto") -> dict[str, Any]:
    """路线规划：支持驾车 / 公交 / 火车，auto 按距离（>120km）自动选火车。

    Args:
        origin: 起点（城市名、地址或 "当前定位"）
        destination: 终点（城市名或地址）
        mode: auto / driving / transit / train

    Returns:
        距离、时长、费用与火车班次等路线信息
    """
    try:
        requested_mode = (mode or "auto").strip().lower()
        allowed_modes = {"auto", "driving", "transit", "train"}
        if requested_mode not in allowed_modes:
            logger.warning(f"[MCP工具] 不支持的交通方式: {mode}")
            return {
                "success": False,
                "route_available": False,
                "data_quality": "failed",
                "is_realtime": False,
                "warnings": [],
                "error": f"不支持的交通方式: {mode}（可选: auto / driving / transit / train）",
                "origin": origin,
                "destination": destination,
                "mode": mode,
                "actual_mode": None,
                "route_info": None,
                "summary": "",
            }

        origin = (origin or "").strip()
        destination = (destination or "").strip()
        if not destination:
            return {
                "success": False,
                "route_available": False,
                "data_quality": "failed",
                "is_realtime": False,
                "warnings": [],
                "error": "目的地不能为空",
                "origin": origin,
                "destination": destination,
                "mode": mode,
                "actual_mode": None,
                "route_info": None,
                "summary": "",
            }

        logger.info(f"[MCP工具] 路线规划: {origin or '当前定位'} → {destination} (请求模式: {requested_mode})")
        amap_key = settings.AMAP_API_KEY

        from mcp_server.services.route_planner import RoutePlanner, RoutePlanningResult

        actual_mode = requested_mode
        # 保留 planner，以便在事件循环关闭前释放其 HTTP 会话
        planner_holder = {}

        async def _do_plan():
            nonlocal actual_mode

            planner = RoutePlanner(amap_key=amap_key, enable_train_info=True, enable_static_map=True)
            planner_holder["planner"] = planner

            def _fail(message: str) -> RoutePlanningResult:
                rr = RoutePlanningResult()
                rr.error = message
                rr.data_quality = "failed"
                rr.is_realtime = False
                return rr

            origin_is_current = origin in ("", "当前定位", "我的位置", "当前位置")
            origin_label = "当前定位" if origin_is_current else origin
            hint_city = None

            if origin_is_current:
                # 「当前定位」走 IP 定位，不交给地理编码
                ip_info = await planner.amap.locate_by_ip()
                if ip_info.get("status") != "success":
                    return _fail(
                        f"无法获取当前定位（IP 定位失败）: {ip_info.get('error', '未知错误')}，请直接指定出发城市"
                    )
                hint_city = ip_info.get("city") or None
                start_loc = ip_info.get("location") or None
                if not start_loc and hint_city:
                    start_loc = await planner.amap.resolve_location(hint_city)
                if not start_loc:
                    return _fail("无法获取当前定位坐标，请直接指定出发城市")
                hint_city = hint_city or await planner._city_hint_from_loc(start_loc)
            else:
                start_loc = await planner.amap.resolve_location(origin)
                if not start_loc:
                    return _fail(f"无法解析出发地地址: {origin}")
                hint_city = await planner._city_hint_from_loc(start_loc)

            # 用起点城市消解目的地歧义（如 杭州→西湖）
            end_loc = await planner.amap.resolve_location(destination, city_hint=hint_city)
            if not end_loc:
                return _fail(f"无法解析目的地地址: {destination}")

            logger.info(f"[MCP工具] Py12306Client 启用: {planner.enable_train_info}")
            logger.info(f"[MCP工具] Py12306Client 实例: {planner.train_client is not None}")
            if not planner.train_client and planner.enable_train_info:
                try:
                    from mcp_server.providers.train12306.client import Py12306Client
                    planner.train_client = Py12306Client(cache_enabled=True, timeout=15)
                    logger.info("[MCP工具] Py12306Client 动态初始化成功")
                except Exception as e:
                    logger.warning(f"[MCP工具] Py12306Client 动态初始化失败: {e}")
                    planner.enable_train_info = False

            # auto：按直线距离选择交通方式
            if requested_mode == "auto":
                distance = _calculate_straight_distance(start_loc, end_loc)
                if distance > 120.0:
                    actual_mode = "train"
                    logger.info(f"[MCP工具] 距离 {distance:.1f}km > 120km，自动选择火车模式")
                else:
                    actual_mode = "driving"
                    logger.info(f"[MCP工具] 距离 {distance:.1f}km <= 120km，自动选择驾车模式")
            else:
                actual_mode = requested_mode

            if actual_mode == "train":
                return await planner._plan_train_route(
                    start="" if origin_is_current else origin,
                    end=destination,
                    start_loc=start_loc,
                    end_loc=end_loc,
                    date=datetime.now().strftime("%Y-%m-%d"),
                    user_real_location=start_loc if origin_is_current else None
                )
            elif actual_mode == "transit":
                return await planner._plan_transit_route(origin_label, destination, start_loc, end_loc, strategy="0")
            else:
                return await planner._plan_driving_route(origin_label, destination, start_loc, end_loc)

        async def _runner():
            try:
                return await _do_plan()
            finally:
                # 会话须在事件循环关闭前释放
                planner = planner_holder.get("planner")
                if planner:
                    await planner.close()

        route_result = asyncio.run(_runner())

        # 把数据质量暴露给调用方，估算结果不标记为 real
        quality = "failed" if route_result.error else getattr(route_result, "data_quality", "real")
        warnings = list(getattr(route_result, "warnings", []))
        if quality == "partial":
            warnings.append("本次路线含估算/非实时数据，请勿据此购票")
        return {
            "success": quality == "real" and route_result.error is None,
            "route_available": route_result.error is None,
            "data_quality": quality,
            "is_realtime": quality == "real",
            "warnings": warnings,
            "error": route_result.error,
            "origin": origin,
            "destination": destination,
            "mode": mode,
            "actual_mode": actual_mode,
            "route_info": route_result.to_dict(),
            "summary": str(route_result)
        }

    except Exception as e:
        logger.error(f"[MCP工具] 路线规划失败: {str(e)}")
        return {"success": False, "error": str(e)}
