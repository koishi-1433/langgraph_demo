"""
mcp_server/instance.py
FastMCP 实例：所有工具、Prompt、Resource 都注册到这个实例上。
"""
from fastmcp import FastMCP

from config.settings import settings

mcp = FastMCP(
    settings.MCP_SERVER_NAME,
    version="2.0.0",
)
