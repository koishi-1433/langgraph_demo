"""
tests/test_mcp_registry.py
MCP 服务端注册契约与不依赖外网的基础工具调用测试。
"""
import asyncio

from app.mcp.adapter import get_mcp_adapter

EXPECTED_TOOLS = [
    "web_search",
    "route_planning",
    "validate_travel_content",
    "format_sources",
    "rag_add_document",
    "rag_query",
    "rag_stats",
    "rag_clear",
    "reverse_geocode",
]


def _run(coro):
    return asyncio.run(coro)


def test_registered_tools_prompts_and_resource():
    async def go():
        adapter = get_mcp_adapter()
        async with adapter:
            tools = await adapter.session.list_tools()
            prompts = await adapter.session.list_prompts()
            resource = str(await adapter.read_resource("travel://standards"))
            return [t.name for t in tools], [p.name for p in prompts], resource

    names, prompts, resource = _run(go())
    assert names == EXPECTED_TOOLS
    assert prompts == ["search_prompt", "route_prompt"]
    assert "旅游信息质量标准" in resource


def test_offline_friendly_tools_and_validation_errors():
    async def go():
        adapter = get_mcp_adapter()
        async with adapter:
            fmt = await adapter.call_tool(
                "format_sources",
                {"sources": [{"title": "示例来源", "url": "https://example.com"}]},
            )
            validation = await adapter.call_tool_json(
                "validate_travel_content", {"content": "# 标题\n内容太短"}
            )
            bad_mode = await adapter.call_tool_json(
                "route_planning", {"origin": "上海", "destination": "杭州", "mode": "fly"}
            )
            empty_dest = await adapter.call_tool_json(
                "route_planning", {"origin": "上海", "destination": "", "mode": "auto"}
            )
            return fmt.content[0].text, validation, bad_mode, empty_dest

    fmt_text, validation, bad_mode, empty_dest = _run(go())
    assert "参考来源" in fmt_text and "示例来源" in fmt_text
    assert validation["passed"] is False
    assert bad_mode["route_available"] is False
    assert "不支持的交通方式" in bad_mode["error"]
    assert empty_dest["route_available"] is False
    assert "目的地不能为空" in empty_dest["error"]
