"""参考来源格式化工具。"""
from datetime import datetime

from mcp_server.instance import mcp


@mcp.tool()
def format_sources(sources: list[dict]) -> str:
    """把来源列表格式化为规范的引用文本。

    Args:
        sources: 来源列表，每项含 title、url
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
