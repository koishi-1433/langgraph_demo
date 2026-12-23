"""
mcp_server/tools/format_sources.py
参考来源格式化工具。
"""
from datetime import datetime

from mcp_server.instance import mcp


@mcp.tool()
def format_sources(sources: list[dict]) -> str:
    """格式化参考来源 - 为攻略添加规范的来源引用

    Args:
        sources: 来源列表，每个包含 title, url

    Returns:
        格式化后的来源文本
    """
    today = datetime.now().strftime("%Y-%m-%d")
    if not sources:
        return f"*信息来源：互联网公开数据 | 整理时间：{today}*"

    lines = ["## 📚 参考来源"]
    for idx, s in enumerate(sources[:10], 1):
        title = s.get("title", "未知来源")
        url = s.get("url", "")
        lines.append(f"{idx}. [{title}]({url})")

    lines.append(f"*整理时间：{today} | 本攻略信息仅供参考，出行前请再次确认*")
    return "\n".join(lines)
