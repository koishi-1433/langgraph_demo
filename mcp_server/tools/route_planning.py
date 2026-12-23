"""路线规划工具：参数校验、调用 RoutePlanner 并封装数据质量元信息。"""
import asyncio
from typing import Any

from mcp_server.instance import mcp
from config.settings import settings
from config.logging import get_logger

logger = get_logger(__name__)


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

        from mcp_server.services.route_planner import RoutePlanner

        async def _runner():
            planner = RoutePlanner(amap_key=amap_key, enable_train_info=True, enable_static_map=True)
            try:
                return await planner.plan_by_mode(origin, destination, requested_mode)
            finally:
                # 会话须在事件循环关闭前释放
                await planner.close()

        route_result = asyncio.run(_runner())
        actual_mode = route_result.actual_mode or requested_mode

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
