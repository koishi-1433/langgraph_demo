"""
mcp_server/tools/rag.py
本地 RAG 知识库工具：入库 / 检索 / 状态 / 清空。
"""
from typing import Any

from mcp_server.instance import mcp
from config.logging import get_logger

logger = get_logger(__name__)


def _rag_service():
    """延迟导入：避免 MCP Server 启动时就加载 5GB 级本地嵌入模型。"""
    from mcp_server.providers.rag.rag_service import get_rag_service
    return get_rag_service()


@mcp.tool()
def rag_add_document(text: str, source: str = "", title: str = "") -> dict[str, Any]:
    """把一段文本切块写入本地旅游知识库（离线 bge-m3 嵌入 + Chroma 持久化）。

    同一 source 下相同内容重复写入会自动覆盖，不会产生重复块。

    Args:
        text: 待入库文本（如一次搜索生成的旅游攻略）
        source: 来源标识，如 "tavily:西安"，用于去重与展示
        title: 展示用标题，缺省时取 source

    Returns:
        入库结果，含 chunks_added / total_chunks / persist_directory
    """
    try:
        logger.info(f"[MCP工具] RAG 入库: source={source or 'workflow'}, 长度={len(text)}")
        return _rag_service().add_document(text=text, source=source, title=title)
    except Exception as e:
        logger.error(f"[MCP工具] RAG 入库失败: {e}")
        return {"success": False, "error": str(e)}


@mcp.tool()
def rag_query(question: str, k: int = 0) -> dict[str, Any]:
    """从本地旅游知识库做语义检索，返回相关片段与可拼接文本 rag_text。

    Args:
        question: 用户问题（用原始输入，而非城市名，检索更贴合意图）
        k: 返回片段数，0 表示使用配置 RAG_TOP_K

    Returns:
        success / hits（含 content、source、title、distance）/ rag_text / total_chunks
    """
    try:
        logger.info(f"[MCP工具] RAG 检索: {question[:80]}")
        return _rag_service().query(question=question, k=k or None)
    except Exception as e:
        logger.error(f"[MCP工具] RAG 检索失败: {e}")
        return {"success": False, "error": str(e), "hits": [], "rag_text": ""}


@mcp.tool()
def rag_stats() -> dict[str, Any]:
    """查询本地 RAG 知识库状态（是否启用、模型、向量块数量、持久化目录）。"""
    try:
        return _rag_service().stats()
    except Exception as e:
        logger.error(f"[MCP工具] RAG 状态查询失败: {e}")
        return {"success": False, "error": str(e)}


@mcp.tool()
def rag_clear(confirm: bool = False) -> dict[str, Any]:
    """清空本地 RAG 知识库（危险操作，必须显式传 confirm=true）。

    Args:
        confirm: 确认标记，False 时仅返回拒绝信息，不执行任何删除
    """
    try:
        return _rag_service().clear(confirm=confirm)
    except Exception as e:
        logger.error(f"[MCP工具] RAG 清空失败: {e}")
        return {"success": False, "error": str(e)}
