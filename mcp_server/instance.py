"""FastMCP 实例：工具、Prompt、Resource 统一注册于此。"""
from fastmcp import FastMCP

from config.settings import settings
from mcp_server import __version__

mcp = FastMCP(
    settings.MCP_SERVER_NAME,
    version=__version__,
)
