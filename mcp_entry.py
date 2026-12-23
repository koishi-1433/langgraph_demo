"""MCP stdio 入口：供桌面客户端以子进程方式拉起并通信。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mcp_server.app import mcp  # noqa: E402

if __name__ == "__main__":
    mcp.run(transport="stdio", show_banner=False)
