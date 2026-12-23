"""pytest 公共夹具：MCP 服务不可达时跳过集成测试。"""
import socket
from urllib.parse import urlparse

import pytest

from config.settings import settings


def _mcp_reachable() -> bool:
    url = (settings.MCP_HTTP_URL or "").strip()
    if not url:
        return True  # 同进程直连，无需探测

    parsed = urlparse(url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False


@pytest.fixture(scope="session")
def require_mcp():
    """MCP 集成测试的前置条件：服务未启动则跳过。"""
    if not _mcp_reachable():
        pytest.skip(f"MCP 服务未启动（{settings.MCP_HTTP_URL}），跳过集成测试")
