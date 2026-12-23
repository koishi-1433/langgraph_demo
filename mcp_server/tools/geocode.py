"""
mcp_server/tools/geocode.py
逆地理编码工具：坐标 → 城市/区县/结构化地址（供前端 GPS 定位与工作流兜底使用）。
"""
import asyncio
from typing import Any

from mcp_server.instance import mcp
from mcp_server.providers.amap.client import UnifiedAMapClient
from config.logging import get_logger

logger = get_logger(__name__)


@mcp.tool()
def reverse_geocode(location: str) -> dict[str, Any]:
    """逆地理编码：把坐标（"经度,纬度"）解析为城市、区县与结构化地址。

    Args:
        location: 坐标字符串，格式 "lng,lat"，例如 "121.473701,31.230416"

    Returns:
        status=success 时包含 city / district / province / formatted_address；
        失败时返回 status=error 与 error 说明
    """
    async def _run():
        client = UnifiedAMapClient()
        try:
            return await client.regeocode(location)
        finally:
            await client.close()

    try:
        if not location or not str(location).strip():
            return {"status": "error", "error": "缺少坐标参数"}
        data = asyncio.run(_run())
        if data and data.get("status") == "success":
            return data
        return {"status": "error", "error": "逆地理编码失败"}
    except Exception as e:
        logger.error(f"[MCP工具] 逆地理编码失败: {e}")
        return {"status": "error", "error": str(e)}
