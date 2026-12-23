"""MCP 服务启动入口（python mcp_http.py）。"""
import asyncio

from mcp_server.app import mcp, run_mcp_http

__all__ = ["mcp", "run_mcp_http"]

if __name__ == "__main__":
    asyncio.run(run_mcp_http())
