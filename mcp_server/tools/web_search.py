"""
mcp_server/tools/web_search.py
旅游信息深度搜索工具：并行查询 Tavily 并归一化为结构化结果。
"""
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any

from langchain_tavily import TavilySearch

from mcp_server.instance import mcp
from config.settings import settings
from config.logging import get_logger

logger = get_logger(__name__)

tavily_client = TavilySearch(
    api_key=settings.TAVILY_API_KEY,
    max_results=settings.TAVILY_MAX_RESULTS,
)


def _coerce_text(value) -> str:
    """把 None / list / dict / str 统一成可读文本，避免把字面 "None" 写进结果"""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return "\n".join(_coerce_text(v) for v in value if v is not None)
    if isinstance(value, dict):
        for key in ("answer", "content", "text", "summary"):
            if value.get(key):
                return _coerce_text(value[key])
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _normalize_tavily_response(response) -> tuple:
    """兼容 Tavily 返回 dict / list 两种形态，返回 (answer, sources)"""
    if isinstance(response, (list, tuple)):
        answers, items = [], []
        for part in response:
            a, r = _normalize_tavily_response(part)
            answers.append(a)
            items.extend(r)
        return "\n".join(x for x in answers if x), items
    if not isinstance(response, dict):
        return _coerce_text(response), []

    answer = _coerce_text(response.get("answer"))
    raw_results = response.get("results") or []
    if isinstance(raw_results, dict):
        raw_results = list(raw_results.values())
    sources = []
    for item in raw_results[:5]:
        if not isinstance(item, dict):
            continue
        sources.append({
            "title": _coerce_text(item.get("title")),
            "url": _coerce_text(item.get("url")),
            "content": _coerce_text(item.get("content"))[:500],
            "score": item.get("score", 0),
        })
    return answer, sources


@mcp.tool()
def web_search(destination: str) -> dict[str, Any]:
    """旅游信息深度搜索工具 - 获取目的地完整信息

    Args:
        destination: 目的地名称（如"西安"、"成都"）

    Returns:
        结构化搜索结果，包含景点、美食、住宿、气候、贴士等多维度信息
    """
    try:
        logger.info(f"[MCP工具] 深度搜索: {destination}")

        queries = [
            f"{destination}必去景点 门票价格 开放时间 2025 2026",
            f"{destination}特色美食 餐厅推荐 人均消费",
            f"{destination}住宿区域 酒店民宿 价格",
            f"{destination}最佳旅游季节 气候 穿衣建议",
            f"{destination}旅游注意事项 避坑 预约",
            f"{destination}经典行程 3日游 路线规划",
        ]

        all_results = []

        def _search_single(query):
            try:
                response = tavily_client.invoke(query)
                answer, sources = _normalize_tavily_response(response)
                return {
                    "query": query,
                    "answer": answer,
                    "sources": sources,
                }
            except Exception as e:
                logger.warning(f"查询失败: {query}, 错误: {e}")
                return None

        with ThreadPoolExecutor(max_workers=6) as executor:
            futures = {executor.submit(_search_single, q): q for q in queries}
            for future in as_completed(futures):
                result = future.result()
                if result:
                    all_results.append(result)

        query_order = {q: i for i, q in enumerate(queries)}
        all_results.sort(key=lambda r: query_order.get(r.get("query", ""), 999))

        search_month = datetime.now().strftime("%Y年%m月")
        combined_text = f"""【目的地】{destination}
【搜索时间】{search_month}
【信息来源】Tavily搜索引擎

"""
        for idx, result in enumerate(all_results, 1):
            combined_text += f"""--- 搜索结果 {idx} ---
查询: {result['query']}
摘要: {result['answer']}

详细来源:
"""
            for source in result['sources']:
                combined_text += f"- [{source['title']}]({source['url']}): {source['content'][:200]}..."
            combined_text += ""

        # P1-10：全部查询失败时返回明确错误态，不返回空壳假装成功
        if not all_results:
            logger.error("[MCP工具] 所有 Tavily 查询均失败，未获取到任何可核查数据")
            return {
                "success": False,
                "error": "所有搜索查询均失败，未获取到任何可核查数据",
                "destination": destination,
                "query_count": len(queries),
                "raw_text": "",
                "structured_data": [],
            }

        return {
            "success": True,
            "error": None,
            "destination": destination,
            "query_count": len(queries),
            "raw_text": combined_text,
            "structured_data": all_results
        }

    except Exception as e:
        logger.error(f"[MCP工具] 搜索失败: {str(e)}")
        return {
            "success": False,
            "destination": destination,
            "error": str(e),
            "raw_text": f"搜索 {destination} 失败: {str(e)}",
            "structured_data": []
        }
