"""MCP 服务端装配与启动入口：注册 tools / prompts / resources。"""
import asyncio

from mcp_server import __version__
from mcp_server.instance import mcp
from config.settings import settings
from config.logging import get_logger

# 导入即完成注册
from mcp_server import prompts as _prompts  # noqa: F401,E402
from mcp_server import resources as _resources  # noqa: F401,E402
from mcp_server import tools as _tools  # noqa: F401,E402

logger = get_logger(__name__)


async def run_mcp_http(host: str | None = None, port: int | None = None,
                       transport: str = "streamable-http"):
    """以 Streamable HTTP 模式运行 MCP 服务（端点 /mcp），地址默认取 settings。"""
    host = host or settings.MCP_HTTP_HOST
    port = port if port is not None else settings.MCP_HTTP_PORT
    endpoint = "/mcp" if transport == "streamable-http" else "/sse"

    tools = [t.name for t in await mcp.list_tools()]
    prompts = [p.name for p in await mcp.list_prompts()]
    resources = [str(r.uri) for r in await mcp.list_resources()]

    logger.info("=" * 60)
    logger.info(f"🚀 MCP 服务器 ({transport}) v{__version__}")
    logger.info(f"   名称: {settings.MCP_SERVER_NAME}")
    logger.info(f"   MCP 端点: http://{host}:{port}{endpoint}")
    logger.info("=" * 60)
    logger.info(f"已注册: {len(tools)} tools, {len(prompts)} prompts, {len(resources)} resources")
    logger.info(f"  tools: {', '.join(tools)}")
    logger.info(f"  prompts: {', '.join(prompts)}")
    logger.info(f"  resources: {', '.join(resources)}")
    logger.info("=" * 60)

    await mcp.run_async(
        transport=transport,
        host=host,
        port=port,
        log_level="info",
    )


__all__ = ["mcp", "run_mcp_http"]

if __name__ == "__main__":
    asyncio.run(run_mcp_http())
