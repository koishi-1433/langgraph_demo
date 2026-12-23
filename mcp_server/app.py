"""
mcp_server/app.py
MCP 服务端装配与启动入口：注册 tools / prompts / resources，支持 Streamable HTTP。
"""
import asyncio

from mcp_server.instance import mcp
from config.settings import settings
from config.logging import get_logger

# 导入即完成注册（FastMCP 装饰器在模块导入时生效）
from mcp_server import prompts as _prompts  # noqa: F401,E402
from mcp_server import resources as _resources  # noqa: F401,E402
from mcp_server import tools as _tools  # noqa: F401,E402

logger = get_logger(__name__)


async def run_mcp_http(host: str = "0.0.0.0", port: int = 9000,
                       transport: str = "streamable-http"):
    """以 Streamable HTTP 模式运行 MCP 服务器（FastMCP 3.x）。

    默认 transport="streamable-http"，端点 /mcp，与 client.py 的
    StreamableHttpTransport 配套。旧 SSE 传输在 FastMCP 3.x 与客户端端点
    推断不兼容（初始化超时），已不再作为默认（DEF-03）。
    """
    endpoint = "/mcp" if transport == "streamable-http" else "/sse"
    logger.info("=" * 60)
    logger.info(f"🚀 MCP 服务器 ({transport}) v2.1")
    logger.info(f"   名称: {settings.MCP_SERVER_NAME}")
    logger.info(f"   MCP 端点: http://{host}:{port}{endpoint}")
    logger.info("=" * 60)
    logger.info("已注册: 9 tools, 2 prompts, 1 resource")
    logger.info("  tools: web_search, route_planning, validate_travel_content, format_sources,")
    logger.info("         rag_add_document, rag_query, rag_stats, rag_clear, reverse_geocode")
    logger.info("  prompts: search_prompt, route_prompt")
    logger.info("  resources: travel://standards")
    logger.info("=" * 60)

    await mcp.run_async(
        transport=transport,
        host=host,
        port=port,
        log_level="info",
    )


# 兼容旧入口名（历史调用）
run_mcp_sse = run_mcp_http


__all__ = ["mcp", "run_mcp_http", "run_mcp_sse"]

if __name__ == "__main__":
    asyncio.run(run_mcp_http())
