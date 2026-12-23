"""FastMCP 实例：工具、Prompt、Resource 统一注册于此。"""
from fastmcp import FastMCP

from config.settings import settings

mcp = FastMCP(
    settings.MCP_SERVER_NAME,
    version="2.0.0",
)
