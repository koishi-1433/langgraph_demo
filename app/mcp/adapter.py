"""MCP 适配器：把 MCP 工具、Prompt、Resource 暴露给应用层。"""

import json
from typing import Any, Callable, List, Optional, Dict
from contextlib import AsyncExitStack
from langchain_core.tools import Tool

from app.mcp.client import get_mcp_client
from config.logging import get_logger

logger = get_logger(__name__)


class MCPAdapter:
    """MCP 适配器（异步长连接，可重入）。"""

    def __init__(self):
        self.mcp_client = get_mcp_client()
        self.tools_cache = {}
        self.prompts_cache = {}
        self.resources_cache = {}

        self._exit_stack = AsyncExitStack()
        self._session = None
        # 可重入计数：仅最外层退出时断开连接
        self._depth = 0

        logger.info("初始化 MCP 适配器实例")

    # 生命周期管理
    async def __aenter__(self):
        """进入上下文；仅最外层建立连接。"""
        if self._depth == 0:
            logger.info("正在建立 MCP 长连接...")
            try:
                self._session = await self._exit_stack.enter_async_context(
                    self.mcp_client.connect()
                )
                logger.info("✓ MCP 长连接已建立")
            except Exception as e:
                logger.error(f"建立连接失败: {e}")
                self._exit_stack = AsyncExitStack()
                raise
        self._depth += 1
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """退出上下文；仅最外层断开连接。"""
        self._depth -= 1
        if self._depth > 0:
            return
        self._depth = 0
        try:
            logger.info("正在断开 MCP 长连接...")
            await self._exit_stack.aclose()
        finally:
            self._session = None
            self._exit_stack = AsyncExitStack()
            logger.info("✓ MCP 连接已断开")

    @property
    def session(self):
        """当前 session；未连接时抛错。"""
        if self._session is None:
            raise RuntimeError(
                "MCPAdapter 未连接! 请在 'async with adapter:' 代码块中使用。"
            )
        return self._session

    # 工具

    async def call_tool(self, tool_name: str, arguments: Dict[str, Any]) -> Any:
        """调用 MCP 工具，返回原生 CallToolResult。"""
        return await self.session.call_tool(tool_name, arguments)

    async def call_tool_json(self, tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """调用 MCP 工具并把 JSON 结果解析为 dict，失败返回错误对象。"""
        result = await self.call_tool(tool_name, arguments)
        content = getattr(result, "content", None)
        if not content:
            return {"success": False, "error": "MCP 工具返回空结果"}
        text = content[0].text
        try:
            data = json.loads(text)
        except (json.JSONDecodeError, TypeError):
            return {"success": False, "error": f"无法解析 MCP 返回: {str(text)[:200]}"}
        return data if isinstance(data, dict) else {"success": False, "error": "MCP 返回不是 JSON 对象", "data": data}

    async def get_langgraph_tools(self) -> List[Tool]:
        """获取 LangGraph 风格的 MCP 工具列表。"""
        try:
            mcp_tools = await self.session.list_tools()

            langgraph_tools = []
            for mcp_tool in mcp_tools:
                tool = Tool(
                    name=mcp_tool.name,
                    description=mcp_tool.description or f"MCP 工具: {mcp_tool.name}",
                    func=None,
                    coroutine=self._create_tool_function(mcp_tool.name)
                )
                langgraph_tools.append(tool)
                self.tools_cache[mcp_tool.name] = mcp_tool

            logger.info(f"✓ 已加载 {len(langgraph_tools)} 个工具")
            return langgraph_tools
        except Exception as e:
            logger.error(f"工具转换失败: {str(e)}")
            raise

    # 工具执行函数通过闭包复用同一个 session
    def _create_tool_function(self, tool_name: str) -> Callable:
        """创建复用当前 session 的工具执行函数。"""

        async def tool_func(**kwargs) -> str:
            try:
                result = await self.session.call_tool(tool_name, kwargs)

                if hasattr(result, 'content') and result.content:
                    return str(result.content[0].text)
                return str(result)

            except Exception as e:
                error_msg = f"工具 {tool_name} 执行失败: {str(e)}"
                logger.error(error_msg)
                return error_msg

        return tool_func

    # Prompt

    async def get_prompt(self, prompt_name: str, **kwargs) -> str:
        """获取 Prompt 内容。"""
        try:
            # 同时支持 arguments={...} 与关键字参数两种写法
            final_arguments = kwargs.get('arguments', kwargs)
            return await self.session.get_prompt(prompt_name, arguments=final_arguments)
        except Exception as e:
            logger.error(f"获取提示词失败: {e}")
            return ""

    # Resource
    async def read_resource(self, resource_uri: str) -> str:
        """读取 Resource 内容。"""
        try:
            return await self.session.read_resource(resource_uri)
        except Exception as e:
            logger.error(f"读取资源失败: {e}")
            return ""

# 全局实例

_adapter: Optional[MCPAdapter] = None


def get_mcp_adapter() -> MCPAdapter:
    global _adapter
    if _adapter is None:
        _adapter = MCPAdapter()
    return _adapter
