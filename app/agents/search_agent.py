"""
Search Agent - 经统一 MCPAdapter 调用 web_search 工具，再用 LLM 生成旅游攻略。
Agent 自身不再直接持有 Tavily 客户端或 API Key。
"""
from datetime import datetime
from typing import Optional

from app.llm.client import LLMClientFactory
from config.logging import get_logger

logger = get_logger(__name__)


class AgentResponse:
    """统一返回格式"""
    def __init__(self, success: bool, content: str = "", metadata: dict = None, error: str = ""):
        self.success = success
        self.content = content
        self.metadata = metadata or {}
        self.error = error


class Search:
    """
    搜索智能体 - 经 MCP 的 web_search 工具获取原始搜索数据，
    流程：MCP 搜索 → LLM 生成攻略 → 格式化来源 → 返回
    """

    def __init__(self, mcp_adapter=None):
        if mcp_adapter is None:
            from app.mcp.adapter import get_mcp_adapter
            mcp_adapter = get_mcp_adapter()
        self.mcp_adapter = mcp_adapter
        self.llm = LLMClientFactory.create_chatter()
        logger.info("✅ 初始化 SearchAgent（统一 MCPAdapter 模式）")

    async def search(self, destination: str) -> AgentResponse:
        """执行旅游搜索并生成攻略"""
        try:
            logger.info(f"🔍 开始生成 {destination} 的景点信息")

            # --- 步骤 A: 通过 MCP 工具搜索 ---
            search_data = await self.mcp_adapter.call_tool_json(
                "web_search", {"destination": destination}
            )
            if not search_data.get("success"):
                error = search_data.get("error") or "web_search 工具未返回有效数据"
                logger.warning(f"⚠️ MCP web_search 失败: {error}")
                return self._fallback_response(destination, error)

            raw_text = search_data.get("raw_text") or ""
            structured_data = search_data.get("structured_data") or []
            query_count = search_data.get("query_count") or len(structured_data)

            # --- 步骤 B: LLM 生成攻略 ---
            prompt = f"""你是一个专业的旅游攻略(只查旅游地信息，不做路线规划)撰写专家。
根据以下从互联网搜索到的关于"{destination}"的原始信息，整理出一份完整、实用、结构清晰的旅游攻略。

【原始搜索数据】
{raw_text[:4000]}

【输出要求】
请直接输出以下格式的旅游攻略（不要添加"以下是攻略"等废话，直接开始正文）：

# {destination}旅游攻略

## 🎯 必去景点（Top 4-6个）
每个景点包含：
- 景点名称
- 50字特色描述
- 建议游玩时长
- 门票参考（如有）

## 💡 景点避坑
针对上述景点，给出3-5条实用的避坑建议

## 🍜 必吃美食（Top 4-6个）
每个美食包含：
- 美食名称
- 特色描述
- 推荐店铺/街区
- 人均消费参考

## 🏨 住宿推荐（3-4个区域/酒店）
包含：
- 区域名称
- 适合人群
- 价格区间
- 优势理由

## 🌤️ 最佳旅游时间
包含：
- 推荐月份及理由
- 需要避开的时段
- 当地气候特点

## 💡 实用贴士（3-5条）
- 省钱技巧
- 预约建议
- 当地礼仪/禁忌

## 📅 经典3日游路线（可选）
### Day 1：
- 上午：...
- 下午：...
- 晚上：...

### Day 2：...

*免责声明：以上信息来源于互联网公开数据，价格、营业时间等可能变动，出行前请再次确认。*
"""

            logger.info("📝 调用 LLM 生成旅游攻略...")
            article = await self.llm.ainvoke(prompt)
            logger.info(f"✅ LLM 生成完成，长度: {len(article)} 字符")

            # --- 步骤 C: 格式化来源 ---
            all_sources = []
            for result in structured_data:
                for source in result.get("sources", []):
                    all_sources.append({
                        "title": source.get("title", ""),
                        "url": source.get("url", "")
                    })

            if all_sources:
                sources_text = "\n\n## 📚 参考来源\n"
                for idx, s in enumerate(all_sources[:10], 1):
                    sources_text += f"{idx}. [{s['title']}]({s['url']})\n"
                today = datetime.now().strftime("%Y-%m-%d")
                sources_text += f"*整理时间：{today} | 本攻略信息仅供参考，出行前请再次确认*"
                article += sources_text

            return AgentResponse(
                success=True,
                content=article,
                metadata={
                    "destination": destination,
                    "query_count": query_count,
                    "article_length": len(article)
                }
            )

        except Exception as e:
            logger.error(f"搜索生成攻略失败: {str(e)}")
            return self._fallback_response(destination, str(e))

    def _fallback_response(self, destination: str, error: str = "") -> AgentResponse:
        """降级方案：明确标记为失败态 + 非实时数据，不再伪装成成功攻略（P1-10）"""
        msg = (
            f"# {destination} 旅游信息\n\n"
            f"⚠️ **以下为通用建议，非实时搜索数据**\n\n"
            f"💡 您可以尝试以下方向：\n"
            f"  - 🔍 **景点**：{destination}的必去景点、门票价格\n"
            f"  - 🍜 **美食**：{destination}的特色美食、推荐餐厅\n"
            f"  - 🏨 **住宿**：{destination}的住宿区域推荐\n"
            f"  - 🌤️ **最佳时间**：{destination}的最佳旅游季节\n\n"
        )
        if error:
            msg += f"⚠️ 提示：搜索服务暂时不可用（{error}），请稍后重试。\n"

        return AgentResponse(
            success=False,
            content=msg,
            metadata={"destination": destination, "fallback": True, "data_quality": "unavailable"},
            error=error or "搜索服务不可用，未获取到实时数据",
        )
