"""
mcp_server/__main__.py
支持 `python -m mcp_server` 启动远程 MCP 服务。
"""
import asyncio

from mcp_server.app import run_mcp_http

if __name__ == "__main__":
    asyncio.run(run_mcp_http())
